#!/usr/bin/env python3
"""Turn unclustered raw items into stable editorial-review clusters."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
import urllib.parse
import uuid
from datetime import datetime, timezone

from processors import cluster_duplicates, editorial_record, interleave_sources, is_non_news_item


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
        "User-Agent": "KhabarnamIntelligence/0.2",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode())
    if not result.get("success"):
        raise RuntimeError(f"D1 {path} failed: {result}")
    return result


def query(sql: str, params: list | None = None) -> dict:
    return d1_request("query", {"sql": sql, "params": params or []})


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
    result_rows = (response.get("result") or [{}])[0].get("results") or []
    excluded_rows = [row for row in result_rows if is_non_news_item(row.get("title", ""), row.get("canonical_url", ""), row.get("content", ""))]
    for offset in range(0, len(excluded_rows), 40):
        chunk = excluded_rows[offset:offset + 40]
        values = ", ".join(["(?, ?, ?)"] * len(chunk))
        params = [value for row in chunk for value in (row["id"], "non-news-category-or-utility", utc_now())]
        query("INSERT OR IGNORE INTO excluded_items (raw_item_id, reason, created_at) VALUES " + values, params)
    result_rows = [row for row in result_rows if not is_non_news_item(row.get("title", ""), row.get("canonical_url", ""), row.get("content", ""))]

    # Remove legacy pending queue entries that consist exclusively of non-news category pages.
    legacy = query(
        """SELECT q.id AS queue_id, q.cluster_id, r.id AS raw_id, r.title, r.canonical_url, r.content
        FROM editorial_queue q JOIN story_sources ss ON ss.cluster_id=q.cluster_id
        JOIN raw_items r ON r.id=ss.raw_item_id WHERE q.status='pending'"""
    )
    legacy_rows = (legacy.get("result") or [{}])[0].get("results") or []
    by_queue = {}
    for row in legacy_rows:
        by_queue.setdefault((row["queue_id"], row["cluster_id"]), []).append(row)
    for (queue_id, cluster_id), rows in by_queue.items():
        if rows and all(is_non_news_item(x.get("title", ""), x.get("canonical_url", ""), x.get("content", "")) for x in rows):
            query("UPDATE editorial_queue SET status='excluded-non-news', updated_at=? WHERE id=? AND status='pending'", [utc_now(), queue_id])
            query("UPDATE story_clusters SET status='excluded-non-news', updated_at=? WHERE id=?", [utc_now(), cluster_id])

    ordered_rows = interleave_sources(result_rows, per_source_streak=1)
    clusters = cluster_duplicates(ordered_rows)
    processed = 0
    cluster_rows = []
    story_source_rows = []
    queue_rows = []

    for group in clusters:
        editorial = editorial_record(group)
        raw_ids = sorted(x["id"] for x in group)
        cluster_id = hashlib.sha256("|".join(raw_ids).encode()).hexdigest()[:32]
        queue_id = hashlib.sha256(("queue|" + cluster_id).encode()).hexdigest()[:32]
        now = utc_now()
        notes = {
            "hashtags": editorial["hashtags"],
            "media_types": editorial["media_types"],
            "importance": editorial["importance"],
            "source_count": editorial["source_count"],
            "raw_item_ids": raw_ids,
            "processing": "deterministic-v1",
        }
        cluster_rows.append([cluster_id, editorial["title"], now, now])
        story_source_rows.extend([[cluster_id, raw_id] for raw_id in raw_ids])
        queue_rows.append([
            queue_id, cluster_id,
            min(0.99, 0.45 + 0.12 * max(0, editorial["source_count"] - 1)),
            json.dumps(notes, ensure_ascii=False), now, now,
        ])
        processed += len(group)

    def insert_multi(table: str, columns: str, rows: list[list], row_sql: str, chunk_size: int,
                     suffix: str = "") -> int:
        inserted = 0
        for offset in range(0, len(rows), chunk_size):
            chunk = rows[offset:offset + chunk_size]
            values = ", ".join([row_sql] * len(chunk))
            params = [value for row in chunk for value in row]
            response = query(f"INSERT OR IGNORE INTO {table} ({columns}) VALUES {values}{suffix}", params)
            result = (response.get("result") or [{}])[0]
            inserted += int((result.get("meta") or {}).get("changes") or 0)
        return inserted

    # Use the supported D1 /query endpoint with multi-row SQLite INSERTs.
    # Chunk sizes stay below conservative bind-parameter limits.
    clusters_inserted = insert_multi(
        "story_clusters", "id, title, created_at, updated_at, status",
        cluster_rows, "(?, ?, ?, ?, 'pending-review')", 20,
    )
    links_inserted = insert_multi(
        "story_sources", "cluster_id, raw_item_id",
        story_source_rows, "(?, ?)", 40,
    )
    queue_inserted = insert_multi(
        "editorial_queue", "id, cluster_id, confidence, notes, created_at, updated_at, status",
        queue_rows, "(?, ?, ?, ?, ?, ?, 'pending')", 15,
    )
    # Auto-publish only technically complete records with traceable original sources.
    # This is not an editorial or political judgement.
    auto_rows = []
    auto_queue_ids = []
    auto_cluster_ids = []
    for group in clusters:
        if not group:
            continue
        valid = all(
            bool((x.get("title") or "").strip()) and len((x.get("title") or "").strip()) >= 8
            and len((x.get("content") or "").strip()) >= 30
            and (x.get("canonical_url") or "").startswith(("http://", "https://"))
            and bool((x.get("source_name") or "").strip())
            for x in group
        )
        if not valid:
            continue
        editorial = editorial_record(group)
        urls = [{"name": x["source_name"], "url": x["canonical_url"]} for x in group]
        names = sorted({x["source_name"] for x in group})
        published_at = editorial["published_at"] or utc_now()
        first_seen = min((x.get("fetched_at") or published_at) for x in group)
        feed_id = hashlib.sha256(("published|" + "|".join(sorted(x["id"] for x in group))).encode()).hexdigest()[:32]
        auto_rows.append([
            feed_id, hashlib.sha256("|".join(sorted(x["id"] for x in group)).encode()).hexdigest()[:32],
            editorial["title"], editorial["summary"], editorial["body"],
            json.dumps(names, ensure_ascii=False), published_at, first_seen,
            editorial["importance"], json.dumps(urls, ensure_ascii=False),
        ])
        auto_queue_ids.append(hashlib.sha256(("queue|" + hashlib.sha256("|".join(sorted(x["id"] for x in group)).encode()).hexdigest()[:32]).encode()).hexdigest()[:32])
        auto_cluster_ids.append(hashlib.sha256("|".join(sorted(x["id"] for x in group)).encode()).hexdigest()[:32])

    auto_published = insert_multi(
        "published_feed",
        "id, cluster_id, title, summary, body, source_names, published_at, first_seen_at, importance, source_urls",
        auto_rows, "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", 8,
    )
    for queue_id, cluster_id in zip(auto_queue_ids, auto_cluster_ids):
        query("UPDATE editorial_queue SET status='published', updated_at=? WHERE id=? AND status='pending'", [utc_now(), queue_id])
        query("UPDATE story_clusters SET status='published', updated_at=? WHERE id=?", [utc_now(), cluster_id])

    # Revisit the existing pending backlog on every run. Older queue items were
    # created before auto-publishing was enabled; without this pass they would
    # remain pending forever even when their source records are technically complete.
    backlog_response = query(
        """SELECT q.id AS queue_id, q.cluster_id, r.id, r.source_id, r.source_name,
        r.canonical_url, r.title, r.content, r.published_at, r.fetched_at,
        r.content_hash, r.media_json
        FROM editorial_queue q
        JOIN story_sources ss ON ss.cluster_id=q.cluster_id
        JOIN raw_items r ON r.id=ss.raw_item_id
        WHERE q.status='pending'
          AND NOT EXISTS (SELECT 1 FROM published_feed pf WHERE pf.cluster_id=q.cluster_id)
        ORDER BY q.created_at ASC LIMIT 3000"""
    )
    backlog_rows = (backlog_response.get("result") or [{}])[0].get("results") or []
    backlog_groups = {}
    for row in backlog_rows:
        key = (row["queue_id"], row["cluster_id"])
        backlog_groups.setdefault(key, []).append(row)

    backlog_feed_rows = []
    backlog_queue_ids = []
    backlog_cluster_ids = []
    for (queue_id, cluster_id), group in backlog_groups.items():
        valid = all(
            bool((x.get("title") or "").strip()) and len((x.get("title") or "").strip()) >= 8
            and len((x.get("content") or "").strip()) >= 30
            and (x.get("canonical_url") or "").startswith(("http://", "https://"))
            and bool((x.get("source_name") or "").strip())
            for x in group
        )
        if not valid or any(is_non_news_item(x.get("title", ""), x.get("canonical_url", ""), x.get("content", "")) for x in group):
            continue
        editorial = editorial_record(group)
        urls = [{"name": x["source_name"], "url": x["canonical_url"]} for x in group]
        names = sorted({x["source_name"] for x in group})
        published_at = editorial["published_at"] or utc_now()
        first_seen = min((x.get("fetched_at") or published_at) for x in group)
        stable_ids = sorted(x["id"] for x in group)
        feed_id = hashlib.sha256(("published|" + "|".join(stable_ids)).encode()).hexdigest()[:32]
        backlog_feed_rows.append([
            feed_id, cluster_id, editorial["title"], editorial["summary"], editorial["body"],
            json.dumps(names, ensure_ascii=False), published_at, first_seen,
            editorial["importance"], json.dumps(urls, ensure_ascii=False),
        ])
        backlog_queue_ids.append(queue_id)
        backlog_cluster_ids.append(cluster_id)

    backlog_published = insert_multi(
        "published_feed",
        "id, cluster_id, title, summary, body, source_names, published_at, first_seen_at, importance, source_urls",
        backlog_feed_rows, "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", 8,
    )
    for queue_id, cluster_id in zip(backlog_queue_ids, backlog_cluster_ids):
        query("UPDATE editorial_queue SET status='published', updated_at=? WHERE id=? AND status='pending'", [utc_now(), queue_id])
        query("UPDATE story_clusters SET status='published', updated_at=? WHERE id=? AND status!='published'", [utc_now(), cluster_id])
    auto_published += backlog_published

    pending_result = query("SELECT COUNT(*) AS count FROM editorial_queue WHERE status='pending'")
    pending_rows = (pending_result.get("result") or [{}])[0].get("results") or []
    pending_queue_total = int(pending_rows[0].get("count") or 0) if pending_rows else 0

    query(
        """INSERT INTO pipeline_runs (id, started_at, finished_at, status, fetched_count,
        inserted_count, error_count, details) VALUES (?, ?, ?, ?, ?, ?, 0, ?)""",
        [run_id, started, utc_now(), "editorial-prepared", len(result_rows), processed,
         json.dumps({"clusters": len(clusters), "published_automatically": True, "auto_published": auto_published, "backlog_published": backlog_published, "excluded_non_news": len(excluded_rows)})],
    )
    print(json.dumps({"run_id": run_id, "raw_items": len(result_rows),
                      "clusters_created_or_confirmed": len(clusters),
                      "clusters_inserted": clusters_inserted,
                      "story_links_inserted": links_inserted,
                      "queue_items_inserted": queue_inserted,
                      "pending_queue_total": pending_queue_total,
                      "items_linked": processed, "auto_published": auto_published, "excluded_non_news": len(excluded_rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
