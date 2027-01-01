#!/usr/bin/env python3
"""Turn unclustered raw items into stable, cross-run editorial story clusters."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
import urllib.parse
import uuid
from datetime import datetime, timezone

from processors import cluster_duplicates, duplicate_similarity, editorial_record, interleave_sources, is_non_news_item


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def d1_request(path: str, payload: dict) -> dict:
    account, database, token = ("".join(os.environ.get(k, "").split()) for k in
                                ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN"))
    if not all((account, database, token)):
        raise RuntimeError("D1 credentials are incomplete; check the three GitHub Actions secrets.")
    endpoint = (f"https://api.cloudflare.com/client/v4/accounts/{urllib.parse.quote(account, safe='')}"
                f"/d1/database/{urllib.parse.quote(database, safe='')}/{path}")
    request = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "User-Agent": "KhabarnamIntelligence/0.3",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode())
    if not result.get("success"):
        raise RuntimeError(f"D1 {path} failed: {result}")
    return result


def query(sql: str, params: list | None = None) -> dict:
    return d1_request("query", {"sql": sql, "params": params or []})


def rows_of(response: dict) -> list[dict]:
    return (response.get("result") or [{}])[0].get("results") or []


def main() -> int:
    required = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        print("D1 is not configured; editorial processing safely skipped.")
        return 0

    started = utc_now()
    run_id = str(uuid.uuid4())
    response = query(
        """SELECT r.id, r.source_id, r.source_name, r.canonical_url, r.title, r.content,
        r.published_at, r.fetched_at, r.content_hash, r.media_json
        FROM raw_items r LEFT JOIN story_sources ss ON ss.raw_item_id=r.id
        WHERE ss.raw_item_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM sources s WHERE s.id=r.source_id AND s.kind='messenger-channel')
          AND NOT EXISTS (SELECT 1 FROM excluded_items x WHERE x.raw_item_id=r.id)
        ORDER BY COALESCE(r.published_at, r.fetched_at) DESC LIMIT 500"""
    )
    result_rows = rows_of(response)
    excluded_rows = [row for row in result_rows if is_non_news_item(row.get("title", ""), row.get("canonical_url", ""), row.get("content", ""))]
    for offset in range(0, len(excluded_rows), 40):
        chunk = excluded_rows[offset:offset + 40]
        values = ", ".join(["(?, ?, ?)"] * len(chunk))
        params = [value for row in chunk for value in (row["id"], "non-news-category-or-utility", utc_now())]
        query("INSERT OR IGNORE INTO excluded_items (raw_item_id, reason, created_at) VALUES " + values, params)
    result_rows = [row for row in result_rows if not is_non_news_item(row.get("title", ""), row.get("canonical_url", ""), row.get("content", ""))]

    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        legacy = query(
            """SELECT q.id AS queue_id, q.cluster_id, r.id AS raw_id, r.title, r.canonical_url, r.content
            FROM editorial_queue q JOIN story_sources ss ON ss.cluster_id=q.cluster_id
            JOIN raw_items r ON r.id=ss.raw_item_id WHERE q.status='pending'"""
        )
        by_queue = {}
        for row in rows_of(legacy):
            by_queue.setdefault((row["queue_id"], row["cluster_id"]), []).append(row)
        for (queue_id, cluster_id), group_rows in by_queue.items():
            if group_rows and all(is_non_news_item(x.get("title", ""), x.get("canonical_url", ""), x.get("content", "")) for x in group_rows):
                query("UPDATE editorial_queue SET status='excluded-non-news', updated_at=? WHERE id=? AND status='pending'", [utc_now(), queue_id])
                query("UPDATE story_clusters SET status='excluded-non-news', updated_at=? WHERE id=?", [utc_now(), cluster_id])

    ordered_rows = interleave_sources(result_rows, per_source_streak=1)
    groups = cluster_duplicates(ordered_rows)
    processed = sum(len(group) for group in groups)
    cluster_rows, story_source_rows, queue_rows = [], [], []
    matched_existing = 0

    # Cross-run matching is only needed when newly collected rows exist. Restrict
    # candidates to recent, non-rejected stories to keep D1 reads bounded.
    existing_groups: dict[str, list[dict]] = {}
    existing_status: dict[str, str] = {}
    active_queue: dict[str, str] = {}
    if groups:
        existing = query(
            """SELECT c.id AS cluster_id, c.title AS cluster_title, c.status AS cluster_status,
            r.id, r.source_id, r.source_name, r.canonical_url, r.title, r.content,
            r.published_at, r.fetched_at, r.content_hash
            FROM story_clusters c JOIN story_sources ss ON ss.cluster_id=c.id
            JOIN raw_items r ON r.id=ss.raw_item_id
            WHERE c.status NOT IN ('rejected','excluded-non-news')
              AND julianday(COALESCE(r.published_at,r.fetched_at)) >= julianday('now','-72 hours')
            ORDER BY COALESCE(r.published_at,r.fetched_at) DESC LIMIT 600"""
        )
        for row in rows_of(existing):
            cid = row["cluster_id"]
            existing_groups.setdefault(cid, []).append(row)
            existing_status[cid] = row.get("cluster_status") or "pending"
        queue_result = query(
            """SELECT cluster_id, status FROM editorial_queue
            WHERE status IN ('pending','needs-review')"""
        )
        active_queue = {row["cluster_id"]: row["status"] for row in rows_of(queue_result) if row.get("cluster_id")}

    for group in groups:
        editorial = editorial_record(group)
        raw_ids = sorted(x["id"] for x in group)
        best_id, best_score = None, 0.0
        for cid, old_rows in existing_groups.items():
            score = max(
                [duplicate_similarity(new_item, old_item) for new_item in group for old_item in old_rows]
                + [duplicate_similarity({"title": editorial["title"]}, {"title": old_rows[0].get("cluster_title", "")})]
            )
            if score >= 0.56 and score > best_score:
                best_id, best_score = cid, score

        if best_id:
            cluster_id = best_id
            matched_existing += 1
        else:
            cluster_id = hashlib.sha256("|".join(raw_ids).encode()).hexdigest()[:32]
            now = utc_now()
            cluster_rows.append([cluster_id, editorial["title"], now, now])
            existing_status[cluster_id] = "pending-review"
            existing_groups[cluster_id] = []

        existing_groups.setdefault(cluster_id, []).extend(group)
        story_source_rows.extend([[cluster_id, raw_id] for raw_id in raw_ids])
        now = utc_now()
        notes = {
            "hashtags": editorial["hashtags"],
            "media_types": editorial["media_types"],
            "importance": editorial["importance"],
            "source_count": editorial["source_count"],
            "raw_item_ids": raw_ids,
            "processing": "persian-aware-cross-run-v2",
            "matched_existing_story": bool(best_id),
            "match_score": round(best_score, 3) if best_id else None,
            "refresh_existing_story": bool(best_id and existing_status.get(cluster_id) == "published"),
        }
        # Reuse an open queue item so a later-arriving source enriches the same
        # review card. Published stories get a fresh review item before revision.
        if cluster_id not in active_queue:
            queue_id = hashlib.sha256(("queue|" + cluster_id + "|" + "|".join(raw_ids)).encode()).hexdigest()[:32]
            queue_rows.append([
                queue_id, cluster_id,
                min(0.99, 0.55 + 0.10 * max(0, editorial["source_count"] - 1)),
                json.dumps(notes, ensure_ascii=False), now, now,
            ])
        else:
            # Keep the existing queue row and let its publish step read all linked sources.
            pass

    def insert_multi(table: str, columns: str, data: list[list], row_sql: str, chunk_size: int,
                     suffix: str = "") -> int:
        inserted = 0
        for offset in range(0, len(data), chunk_size):
            chunk = data[offset:offset + chunk_size]
            values = ", ".join([row_sql] * len(chunk))
            params = [value for row in chunk for value in row]
            response = query(f"INSERT OR IGNORE INTO {table} ({columns}) VALUES {values}{suffix}", params)
            result = (response.get("result") or [{}])[0]
            inserted += int((result.get("meta") or {}).get("changes") or 0)
        return inserted

    clusters_inserted = insert_multi(
        "story_clusters", "id, title, created_at, updated_at, status",
        cluster_rows, "(?, ?, ?, ?, 'pending-review')", 20,
    )
    links_inserted = insert_multi(
        "story_sources", "cluster_id, raw_item_id", story_source_rows, "(?, ?)", 40,
    )
    queue_inserted = insert_multi(
        "editorial_queue", "id, cluster_id, confidence, notes, created_at, updated_at, status",
        queue_rows, "(?, ?, ?, ?, ?, ?, 'pending')", 15,
    )
    if best_id if False else False:
        pass

    # Touch matched clusters once per run; no source rows or queue rows are rewritten.
    matched_ids = sorted({row[0] for row in story_source_rows if row[0] not in {x[0] for x in cluster_rows}})
    for offset in range(0, len(matched_ids), 40):
        chunk = matched_ids[offset:offset + 40]
        if chunk:
            query("UPDATE story_clusters SET updated_at=? WHERE id IN (" + ",".join(["?"] * len(chunk)) + ")", [utc_now(), *chunk])

    pending_queue_total = None
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        pending_result = query("SELECT COUNT(*) AS count FROM editorial_queue WHERE status='pending'")
        pending_rows = rows_of(pending_result)
        pending_queue_total = int(pending_rows[0].get("count") or 0) if pending_rows else 0

    query(
        """INSERT INTO pipeline_runs (id, started_at, finished_at, status, fetched_count,
        inserted_count, error_count, details) VALUES (?, ?, ?, ?, ?, ?, 0, ?)""",
        [run_id, started, utc_now(), "editorial-prepared", len(result_rows), processed,
         json.dumps({"clusters": len(groups), "new_clusters": clusters_inserted,
                     "matched_existing_stories": matched_existing,
                     "published_automatically": False, "excluded_non_news": len(excluded_rows)})],
    )
    print(json.dumps({"run_id": run_id, "raw_items": len(result_rows),
                      "clusters_created_or_confirmed": len(groups),
                      "clusters_inserted": clusters_inserted,
                      "existing_stories_matched": matched_existing,
                      "story_links_inserted": links_inserted,
                      "queue_items_inserted": queue_inserted,
                      "pending_queue_total": pending_queue_total,
                      "items_linked": processed, "auto_published": 0,
                      "excluded_non_news": len(excluded_rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
