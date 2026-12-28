#!/usr/bin/env python3
"""Basic RSS/Atom collector. Sources remain disabled until explicitly configured."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))
USER_AGENT = "KhabarnamIntelligence/0.1 (+https://github.com/sardardiiba-cyber/khabarnam-intelligence)"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def canonicalize(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query = [(k, v) for k, v in query if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}]
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urllib.parse.urlencode(query), ""))


def child_text(node: ET.Element, names: tuple[str, ...]) -> str:
    for child in list(node):
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag in names:
            return clean_text(" ".join(child.itertext()))
    return ""


def parse_feed(xml_data: bytes, source: dict) -> list[dict]:
    root = ET.fromstring(xml_data)
    root_tag = root.tag.rsplit("}", 1)[-1].lower()
    entries = []
    if root_tag == "rss" or root_tag == "rdf":
        entries = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() == "item"]
    else:
        entries = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() == "entry"]

    result = []
    for entry in entries[: int(CONFIG.get("max_items_per_source", 30))]:
        title = child_text(entry, ("title",))
        link = ""
        for child in list(entry):
            tag = child.tag.rsplit("}", 1)[-1].lower()
            if tag == "link":
                href = child.attrib.get("href")
                rel = child.attrib.get("rel", "alternate")
                link = href if href and rel == "alternate" else (link or clean_text(child.text))
        link = link or child_text(entry, ("guid", "id"))
        description = child_text(entry, ("encoded", "description", "summary", "content"))
        published = child_text(entry, ("pubdate", "published", "updated", "date"))
        if not title or not link:
            continue
        canonical = canonicalize(urllib.parse.urljoin(source["url"], link))
        digest = hashlib.sha256((title + "\n" + description).encode("utf-8")).hexdigest()
        result.append({
            "id": str(uuid.uuid4()),
            "source_id": source["id"],
            "source_name": source["name"],
            "canonical_url": canonical,
            "title": title[:1000],
            "content": description[:20000],
            "published_at": published[:100] or None,
            "fetched_at": utc_now(),
            "content_hash": digest,
            "raw_payload": json.dumps({"title": title, "description": description, "link": link}, ensure_ascii=False),
        })
    return result


def fetch_source(source: dict) -> tuple[dict, list[dict], str | None]:
    request = urllib.request.Request(source["url"], headers={"User-Agent": USER_AGENT, "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = response.read(2_000_000)
        return source, parse_feed(payload, source), None
    except Exception as exc:  # noqa: BLE001 - record source-level failure and continue
        return source, [], f"{type(exc).__name__}: {exc}"


def d1_query(sql: str, params: list) -> dict:
    account = os.environ["CF_ACCOUNT_ID"]
    database = os.environ["CF_D1_DATABASE_ID"]
    token = os.environ["CF_D1_API_TOKEN"]
    endpoint = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"
    body = json.dumps({"sql": sql, "params": params}).encode()
    request = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("success"):
        raise RuntimeError(f"D1 query failed: {result}")
    return result


def sync_source_registry() -> None:
    """Upsert configured source metadata before inserting any collected items."""
    for source in CONFIG.get("sources", []):
        d1_query(
            """INSERT INTO sources (id, name, kind, category, status, endpoint, adapter, enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name, kind=excluded.kind, category=excluded.category,
              status=excluded.status, endpoint=excluded.endpoint, adapter=excluded.adapter,
              enabled=excluded.enabled, updated_at=CURRENT_TIMESTAMP""",
            [source["id"], source["name"], source.get("kind", "publisher"),
             source.get("category", "general-news"), source.get("status", "needs-verification"),
             source.get("url") or None, source.get("adapter", "rss-or-html"),
             1 if source.get("enabled") else 0],
        )


def main() -> int:
    active = [s for s in CONFIG.get("sources", []) if s.get("enabled") and s.get("url")]

    required = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        print("Missing required GitHub secrets: " + ", ".join(missing), file=sys.stderr)
        return 2

    sync_source_registry()
    if not active:
        print("Source registry synchronized; no enabled sources with URLs, collection skipped safely.")
        return 0

    started = utc_now()
    fetched_count = inserted_count = error_count = 0
    run_id = str(uuid.uuid4())
    results = []
    workers = max(1, min(int(CONFIG.get("global_concurrency", 4)), len(active)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_source, source) for source in active]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())

    for source, items, error in results:
        if error:
            error_count += 1
            print(f"Source error [{source['name']}]: {error}")
            continue
        fetched_count += len(items)
        for item in items:
            try:
                d1_query(
                    """INSERT OR IGNORE INTO raw_items
                    (id, source_id, source_name, canonical_url, title, content, published_at, fetched_at, content_hash, raw_payload)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [item[k] for k in ("id", "source_id", "source_name", "canonical_url", "title", "content", "published_at", "fetched_at", "content_hash", "raw_payload")],
                )
                inserted_count += 1
            except Exception as exc:  # noqa: BLE001
                error_count += 1
                print(f"Insert error [{source['name']}]: {exc}")

    finished = utc_now()
    d1_query(
        """INSERT INTO pipeline_runs (id, started_at, finished_at, status, fetched_count, inserted_count, error_count, details)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [run_id, started, finished, "completed" if error_count == 0 else "completed_with_errors",
         fetched_count, inserted_count, error_count, json.dumps({"active_sources": len(active)})],
    )
    print(json.dumps({"run_id": run_id, "fetched": fetched_count, "insert_attempts": inserted_count, "errors": error_count}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
