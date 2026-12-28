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

from processors import cluster_duplicates, editorial_record, interleave_sources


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


def batch(statements: list[dict]) -> dict:
    # Cloudflare D1 exposes single-statement /query, not a /batch route.
    # Preserve the pipeline's statement ordering and return per-statement results.
    return {"result": [query(statement["sql"], statement.get("params", []))
                       for statement in statements]}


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
        ORDER BY COALESCE(r.published_at, r.fetched_at) DESC LIMIT 500"""
    )
    result_rows = (response.get("result") or [{}])[0].get("results") or []
    ordered_rows = interleave_sources(result_rows, per_source_streak=1)
    clusters = cluster_duplicates(ordered_rows)
    processed = 0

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
        statements = [
            {"sql": """INSERT OR IGNORE INTO story_clusters (id, title, created_at, updated_at, status)
                       VALUES (?, ?, ?, ?, 'pending-review')""",
             "params": [cluster_id, editorial["title"], now, now]},
        ]
        for raw_id in raw_ids:
            statements.append({
                "sql": "INSERT OR IGNORE INTO story_sources (cluster_id, raw_item_id) VALUES (?, ?)",
                "params": [cluster_id, raw_id],
            })
        statements.append({
            "sql": """INSERT OR IGNORE INTO editorial_queue
            (id, cluster_id, status, confidence, notes, created_at, updated_at)
            VALUES (?, ?, 'pending', ?, ?, ?, ?)""",
            "params": [queue_id, cluster_id, min(0.99, 0.45 + 0.12 * max(0, editorial["source_count"] - 1)),
                       json.dumps(notes, ensure_ascii=False), now, now],
        })
        batch(statements)
        processed += len(group)

    query(
        """INSERT INTO pipeline_runs (id, started_at, finished_at, status, fetched_count,
        inserted_count, error_count, details) VALUES (?, ?, ?, ?, ?, ?, 0, ?)""",
        [run_id, started, utc_now(), "editorial-prepared", len(result_rows), processed,
         json.dumps({"clusters": len(clusters), "published_automatically": False})],
    )
    print(json.dumps({"run_id": run_id, "raw_items": len(result_rows),
                      "clusters_created_or_confirmed": len(clusters),
                      "items_linked": processed, "auto_published": 0}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
