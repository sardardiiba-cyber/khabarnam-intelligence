#!/usr/bin/env python3
"""Polite, restart-safe source collector for RSS/Atom and experimental public pages."""
from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))
HTTP = CONFIG.get("http", {})
USER_AGENT = HTTP.get("user_agent", "KhabarnamIntelligence/0.2")
TIMEOUT = int(HTTP.get("timeout_seconds", 20))
MAX_BYTES = int(HTTP.get("max_response_bytes", 3_000_000))
RETRIES = int(HTTP.get("retries", 3))
BACKOFF_BASE = float(HTTP.get("backoff_base_seconds", 2))
BACKOFF_MAX = float(HTTP.get("backoff_max_seconds", 90))
_HOST_LOCKS: dict[str, threading.BoundedSemaphore] = {}
_HOST_LOCKS_GUARD = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_time(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def clean_text(value: str | None) -> str:
    """Remove markup and common decorative/promotional clutter without rewriting the report."""
    if not value:
        return ""
    value = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value, flags=re.I | re.S)
    value = html.unescape(re.sub(r"<[^>]+>", " ", value))
    value = re.sub(r"(?m)^\s*[━─═_*•·]{3,}\s*$", " ", value)
    value = re.sub(r"(?m)^\s*(?:برای عضویت|عضویت در کانال|کانال ما|ما را دنبال کنید|دنبال کنید|لینک کانال|ارسال به دوستان|بازنشر با ذکر منبع)\s*[:：]?.*$", " ", value, flags=re.I)
    value = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]{2,}", " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()

def canonicalize(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "ref"}]
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"),
                                    urllib.parse.urlencode(query), ""))


def host_semaphore(url: str) -> threading.BoundedSemaphore:
    host = urllib.parse.urlsplit(url).netloc.lower()
    with _HOST_LOCKS_GUARD:
        if host not in _HOST_LOCKS:
            _HOST_LOCKS[host] = threading.BoundedSemaphore(max(1, int(CONFIG.get("per_host_concurrency", 2))))
        return _HOST_LOCKS[host]


def d1_credentials() -> tuple[str, str, str]:
    """Read D1 credentials while trimming accidental whitespace/newlines from secrets."""
    values = tuple("".join(os.environ.get(k, "").split()) for k in
                   ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN"))
    if not all(values):
        raise RuntimeError("D1 credentials are incomplete; check the three GitHub Actions secrets.")
    account, database, token = values
    if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", database):
        raise RuntimeError("CF_D1_DATABASE_ID must be the D1 database UUID from Cloudflare Dashboard.")
    return account, database, token


def d1_query(sql: str, params: list | None = None) -> dict:
    account, database, token = d1_credentials()
    endpoint = (f"https://api.cloudflare.com/client/v4/accounts/{urllib.parse.quote(account, safe='')}"
                f"/d1/database/{urllib.parse.quote(database, safe='')}/query")
    body = json.dumps({"sql": sql, "params": params or []}).encode()
    request = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": USER_AGENT,
    })
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        raise RuntimeError(f"Cloudflare D1 API HTTP {exc.code}: {detail}") from None
    if not payload.get("success"):
        raise RuntimeError(f"D1 query failed: {payload}")
    return payload


def first_result(payload: dict) -> dict:
    result = payload.get("result") or []
    return result[0] if result and isinstance(result[0], dict) else {}


def query_rows(sql: str, params: list | None = None) -> list[dict]:
    return first_result(d1_query(sql, params)).get("results") or []


def changed_rows(payload: dict) -> int:
    return int((first_result(payload).get("meta") or {}).get("changes") or 0)


def sync_source_registry() -> None:
    sources = CONFIG.get("sources", [])
    # D1's SQL query endpoint accepts one statement, so use SQLite multi-row
    # VALUES with conservative chunks to stay below bind-variable limits.
    for offset in range(0, len(sources), 10):
        chunk = sources[offset:offset + 10]
        row_sql = "(" + ", ".join(["?"] * 8) + ", CURRENT_TIMESTAMP)"
        values_sql = ", ".join([row_sql] * len(chunk))
        params = []
        for source in chunk:
            params.extend([
                source["id"], source["name"], source.get("kind", "publisher"),
                source.get("category", "general-news"), source.get("status", "needs-verification"),
                source.get("url") or None, source.get("adapter", "rss"),
                1 if source_is_collectable(source) else 0,
            ])
        d1_query(
            """INSERT INTO sources (id, name, kind, category, status, endpoint, adapter, enabled, updated_at)
            VALUES """ + values_sql + """
            ON CONFLICT(id) DO UPDATE SET name=excluded.name, kind=excluded.kind,
            category=excluded.category, status=excluded.status, endpoint=excluded.endpoint,
            adapter=excluded.adapter, enabled=excluded.enabled, updated_at=CURRENT_TIMESTAMP""",
            params,
        )


def get_source_state(source_id: str) -> dict:
    rows = query_rows(
        "SELECT etag, last_modified, consecutive_failures, disabled_until FROM source_state WHERE source_id=?",
        [source_id],
    )
    return rows[0] if rows else {}


def update_source_state(source_id: str, *, etag: str | None = None, last_modified: str | None = None,
                        failure_count: int = 0, disabled_until: str | None = None) -> None:
    d1_query(
        """INSERT INTO source_state (source_id, last_checked_at, last_success_at, etag, last_modified,
        consecutive_failures, disabled_until) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_id) DO UPDATE SET last_checked_at=excluded.last_checked_at,
        last_success_at=CASE WHEN excluded.consecutive_failures=0 THEN excluded.last_checked_at ELSE source_state.last_success_at END,
        etag=COALESCE(excluded.etag, source_state.etag),
        last_modified=COALESCE(excluded.last_modified, source_state.last_modified),
        consecutive_failures=excluded.consecutive_failures, disabled_until=excluded.disabled_until""",
        [source_id, utc_now(), utc_now() if failure_count == 0 else None, etag, last_modified, failure_count, disabled_until],
    )


class PageExtractor(HTMLParser):
    """Small dependency-free extractor for public HTML pages (best effort, not a JS renderer)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[dict] = []
        self.meta: dict[str, str] = {}
        self._anchor: dict | None = None
        self._anchor_text: list[str] = []
        self._article_depth = 0
        self._article: dict | None = None
        self.articles: list[dict] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag.lower() == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta[key] = a["content"]
        if tag.lower() == "a" and a.get("href"):
            self._anchor = {"href": a["href"], "title": a.get("title", "")}
            self._anchor_text = []
        if tag.lower() in {"article"}:
            self._article_depth += 1
            if self._article_depth == 1:
                self._article = {"text": [], "links": []}

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor_text.append(data)
        if self._article is not None:
            self._article["text"].append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._anchor is not None:
            self._anchor["text"] = clean_text(" ".join(self._anchor_text))
            self.links.append(self._anchor)
            if self._article is not None:
                self._article["links"].append(self._anchor)
            self._anchor = None
            self._anchor_text = []
        if tag.lower() == "article" and self._article_depth:
            self._article_depth -= 1
            if self._article_depth == 0 and self._article:
                self.articles.append(self._article)
                self._article = None


def item_from_parts(source: dict, title: str, url: str, content: str = "", published: str | None = None,
                    media: list | None = None) -> dict | None:
    title = clean_text(title)
    canonical = canonicalize(urllib.parse.urljoin(source["url"], url))
    if not title or not canonical.startswith(("http://", "https://")):
        return None
    if any(blocked in urllib.parse.urlsplit(canonical).netloc.lower()
           for blocked in CONFIG.get("policies", {}).get("excluded_domains", [])):
        return None
    if is_non_news_item(title, canonical, content):
        return None
    text_for_hash = re.sub(r"\W+", " ", (title + " " + clean_text(content)).lower()).strip()
    digest = hashlib.sha256(text_for_hash.encode("utf-8")).hexdigest()
    return {
        "id": str(uuid.uuid4()), "source_id": source["id"], "source_name": source["name"],
        "canonical_url": canonical, "title": title[:1000], "content": clean_text(content)[:30000],
        "published_at": parse_time(published), "fetched_at": utc_now(), "content_hash": digest,
        "raw_payload": json.dumps({"title": title, "content": content, "url": url}, ensure_ascii=False),
        "media_json": json.dumps(media or [], ensure_ascii=False),
        "original_publisher": source.get("original_publisher"),
    }


def parse_feed(xml_data: bytes, source: dict) -> list[dict]:
    root = ET.fromstring(xml_data)
    root_tag = root.tag.rsplit("}", 1)[-1].lower()
    entries = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() in
               ({"item"} if root_tag in {"rss", "rdf"} else {"entry"})]
    output = []
    for entry in entries[:int(CONFIG.get("max_items_per_source", 50))]:
        title = next((clean_text(" ".join(c.itertext())) for c in list(entry)
                      if c.tag.rsplit("}", 1)[-1].lower() == "title"), "")
        link = ""
        media = []
        for child in list(entry):
            tag = child.tag.rsplit("}", 1)[-1].lower()
            if tag == "link":
                href = child.attrib.get("href")
                if href and child.attrib.get("rel", "alternate") == "alternate":
                    link = href
                elif child.text and not link:
                    link = clean_text(child.text)
            if tag == "enclosure" and child.attrib.get("url"):
                media.append({"url": urllib.parse.urljoin(source["url"], child.attrib["url"]),
                              "type": child.attrib.get("type", ""), "kind": "enclosure"})
            if tag in {"content", "thumbnail"} and child.attrib.get("url"):
                media.append({"url": urllib.parse.urljoin(source["url"], child.attrib["url"]),
                              "type": child.attrib.get("type", ""), "kind": tag})
        if not link:
            for c in list(entry):
                if c.tag.rsplit("}", 1)[-1].lower() in {"guid", "id"}:
                    link = clean_text(c.text)
                    break
        description = ""
        published = ""
        for c in list(entry):
            tag = c.tag.rsplit("}", 1)[-1].lower()
            if tag in {"description", "summary", "encoded", "content"} and not description:
                description = " ".join(c.itertext())
            if tag in {"pubdate", "published", "updated", "date"} and not published:
                published = clean_text(c.text)
        # Some publishers embed their lead image directly in the RSS description
        # rather than using media:thumbnail or an image enclosure.
        for match in re.finditer(r"<img\\b[^>]*>", description, flags=re.I):
            tag_html = match.group(0)
            image_match = re.search(r"(?:src|data-src)\\s*=\\s*['\\\"]([^'\\\"]+)['\\\"]", tag_html, flags=re.I)
            if image_match:
                image_url = urllib.parse.urljoin(source["url"], html.unescape(image_match.group(1).strip()))
                if image_url.startswith(("https://", "http://")):
                    media.append({"url": image_url, "type": "image", "kind": "description-image"})
        item = item_from_parts(source, title, link, description, published, media[:6])
        if item:
            output.append(item)
    return output


def is_non_news_item(title: str, url: str, content: str = "") -> bool:
    """Reject category landing pages and clearly non-news utility/entertainment items."""
    title_n = re.sub(r"\s+", " ", clean_text(title)).strip(" -:|")
    title_key = title_n.casefold()
    category_labels = {
        "خودرو", "خودروها", "خودرو و حمل و نقل", "گوشی", "موبایل", "تلفن همراه",
        "قیمت گوشی", "فال", "فال روزانه", "فال حافظ", "سرگرمی", "آگهی", "نیازمندی",
        "فروشگاه", "محصولات", "خرید و فروش", "جدول", "آب و هوا"
    }
    if title_key in category_labels:
        return True
    if re.match(r"^(?:فال(?: امروز| روزانه| حافظ)?|طالع بینی|horoscope)\b", title_key, re.I):
        return True
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path).casefold()
    segments = [re.sub(r"[-_]+", " ", x).strip() for x in path.split("/") if x]
    blocked_segments = {
        "car", "cars", "automobile", "auto", "mobile", "mobiles", "phone", "phones",
        "horoscope", "fortune", "entertainment", "classifieds", "shop", "store",
        "خودرو", "خودروها", "گوشی", "موبایل", "تلفن همراه", "فال", "سرگرمی",
        "آگهی", "نیازمندی", "فروشگاه"
    }
    # Category landing pages end at the blocked section slug. Keep article
    # detail pages nested below it (e.g. /car/news/story-123).
    return bool(segments and segments[-1] in blocked_segments)


def parse_public_html(data: bytes, source: dict) -> list[dict]:
    parser = PageExtractor()
    parser.feed(data.decode("utf-8", errors="replace"))
    output = []
    seen = set()

    # Eitaa channel biography/description is page-level metadata, not a post.
    # Only links with a numeric post ID are accepted; never fall back to og:description.
    if source.get("adapter") == "eitaa-public":
        channel_path = urllib.parse.urlsplit(source["url"]).path.rstrip("/")
        channel_bio = clean_text(parser.meta.get("og:description") or parser.meta.get("description") or "")
        for link in parser.links:
            absolute = urllib.parse.urljoin(source["url"], link["href"])
            path = urllib.parse.urlsplit(absolute).path.rstrip("/")
            tail = path[len(channel_path):].strip("/") if path.startswith(channel_path + "/") else ""
            title = clean_text(link.get("text") or link.get("title") or "")
            if not tail.isdigit() or len(title) < 8 or absolute in seen:
                continue
            if channel_bio and (title == channel_bio or channel_bio in title):
                title = title.replace(channel_bio, "").strip()
            if not title or is_non_news_item(title, absolute, title):
                continue
            item = item_from_parts(source, title, absolute, title)
            if item:
                output.append(item)
                seen.add(absolute)
        return output[:int(CONFIG.get("max_items_per_source", 50))]

    for article in parser.articles:
        text = clean_text(" ".join(article["text"]))
        for link in article["links"]:
            title = clean_text(link.get("text") or link.get("title") or "")
            url = urllib.parse.urljoin(source["url"], link["href"])
            if title and url not in seen and len(title) > 12 and not is_non_news_item(title, url, text):
                item = item_from_parts(source, title, url, text)
                if item:
                    output.append(item)
                    seen.add(url)
    if not output:
        og_title = parser.meta.get("og:title") or parser.meta.get("twitter:title")
        og_url = parser.meta.get("og:url") or source["url"]
        og_desc = parser.meta.get("og:description") or parser.meta.get("description", "")
        if og_title and not is_non_news_item(og_title, og_url, og_desc):
            item = item_from_parts(source, og_title, og_url, og_desc)
            if item:
                output.append(item)
    return output[:int(CONFIG.get("max_items_per_source", 50))]

def fetch_source(source: dict) -> tuple[dict, list[dict], str | None, str]:
    state = get_source_state(source["id"])
    disabled_until = state.get("disabled_until")
    if disabled_until:
        try:
            if datetime.fromisoformat(disabled_until.replace("Z", "+00:00")) > datetime.now(timezone.utc):
                return source, [], None, "cooldown"
        except ValueError:
            pass
    headers = {"User-Agent": USER_AGENT, "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml, text/html"}
    if state.get("etag"):
        headers["If-None-Match"] = state["etag"]
    if state.get("last_modified"):
        headers["If-Modified-Since"] = state["last_modified"]
    request = urllib.request.Request(source["url"], headers=headers)
    semaphore = host_semaphore(source["url"])
    for attempt in range(RETRIES + 1):
        try:
            with semaphore:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    payload = response.read(MAX_BYTES + 1)
                    if len(payload) > MAX_BYTES:
                        raise ValueError(f"response exceeds {MAX_BYTES} bytes")
                    etag = response.headers.get("ETag")
                    modified = response.headers.get("Last-Modified")
                    content_type = response.headers.get("Content-Type", "").lower()
            if "html" in content_type or source.get("adapter") == "eitaa-public":
                items = parse_public_html(payload, source)
            else:
                items = parse_feed(payload, source)
            update_source_state(source["id"], etag=etag, last_modified=modified, failure_count=0, disabled_until=None)
            return source, items, None, "ok"
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                update_source_state(source["id"], failure_count=0, disabled_until=None)
                return source, [], None, "not-modified"
            retryable = exc.code == 429 or 500 <= exc.code <= 599
            if not retryable or attempt >= RETRIES:
                failures = int(state.get("consecutive_failures") or 0) + 1
                cooldown = (datetime.now(timezone.utc).timestamp() + min(BACKOFF_MAX, BACKOFF_BASE * (2 ** failures))) if exc.code == 429 else None
                update_source_state(source["id"], failure_count=failures,
                                    disabled_until=datetime.fromtimestamp(cooldown, timezone.utc).isoformat() if cooldown else None)
                return source, [], f"HTTP {exc.code}: {exc.reason}", "error"
        except Exception as exc:
            if attempt >= RETRIES:
                failures = int(state.get("consecutive_failures") or 0) + 1
                update_source_state(source["id"], failure_count=failures)
                return source, [], f"{type(exc).__name__}: {exc}", "error"
        delay = min(BACKOFF_MAX, BACKOFF_BASE * (2 ** attempt)) + random.uniform(0, 0.75)
        time.sleep(delay)
    return source, [], "retry limit reached", "error"


def save_item(item: dict) -> int:
    payload = d1_query(
        """INSERT OR IGNORE INTO raw_items
        (id, source_id, source_name, canonical_url, title, content, published_at, fetched_at,
         content_hash, raw_payload, original_publisher, media_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [item[k] for k in ("id", "source_id", "source_name", "canonical_url", "title", "content",
                           "published_at", "fetched_at", "content_hash", "raw_payload",
                           "original_publisher", "media_json")],
    )
    return changed_rows(payload)


def source_is_collectable(source: dict) -> bool:
    """Fail closed: only enabled, verified Iran-based endpoints may be fetched."""
    policies = CONFIG.get("policies", {})
    if not source.get("enabled") or not source.get("url"):
        return False
    if source.get("country_code") != policies.get("allowed_source_country", "IR"):
        return False
    if source.get("country_verified") is not True:
        return False
    if source.get("kind") == "messenger-platform":
        return False
    if source.get("kind") == "messenger-channel" and source.get("user_selected") is not True:
        return False
    return True


def main() -> int:
    configured = [s for s in CONFIG.get("sources", []) if s.get("enabled") and s.get("url")]
    active = [s for s in configured if source_is_collectable(s)]
    rejected = [s for s in configured if not source_is_collectable(s)]
    if rejected:
        names = ", ".join(str(s.get("id", "unknown")) for s in rejected)
        print(f"Skipped sources failing Iran verification or explicit-selection policy: {names}")
    if any("bbc" in urllib.parse.urlsplit(s["url"]).netloc.lower() for s in active):
        print("Blocked source configuration: BBC domains are not permitted.", file=sys.stderr)
        return 3
    required = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN")
    missing = [key for key in required if not os.environ.get(key)]
    if not active and missing:
        print("No enabled endpoints and D1 secrets are not configured; safe no-op.")
        return 0
    if missing:
        print("Missing required GitHub secrets: " + ", ".join(missing), file=sys.stderr)
        return 2

    # Source configuration changes trigger non-scheduled runs; avoid rewriting the registry on every poll.
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        sync_source_registry()
    if not active:
        print("Source registry synchronized; no enabled endpoints configured. Collection skipped safely.")
        return 0

    started = utc_now()
    fetched_count = inserted_count = error_count = skipped_count = 0
    run_id = str(uuid.uuid4())
    workers = max(1, min(int(CONFIG.get("global_concurrency", 6)), len(active)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(fetch_source, active))

    collected_items = []
    for source, items, error, status in results:
        if status in {"cooldown", "not-modified"}:
            skipped_count += 1
            print(f"Source skipped [{source['name']}]: {status}")
            continue
        if error:
            error_count += 1
            print(f"Source error [{source['name']}]: {error}")
            continue
        fetched_count += len(items)
        print(f"Source fetched [{source['name']}]: {len(items)} entries")
        collected_items.extend(items)

    # Batch inserts sharply reduce D1 API round trips while preserving idempotency.
    for offset in range(0, len(collected_items), 8):
        chunk = collected_items[offset:offset + 8]
        row_sql = "(" + ", ".join(["?"] * 12) + ")"
        values_sql = ", ".join([row_sql] * len(chunk))
        params = []
        for item in chunk:
            params.extend([item[k] for k in ("id", "source_id", "source_name", "canonical_url", "title", "content",
                                             "published_at", "fetched_at", "content_hash", "raw_payload",
                                             "original_publisher", "media_json")])
        try:
            payload = d1_query(
                """INSERT OR IGNORE INTO raw_items
                (id, source_id, source_name, canonical_url, title, content, published_at, fetched_at,
                 content_hash, raw_payload, original_publisher, media_json)
                VALUES """ + values_sql,
                params,
            )
            inserted_count += changed_rows(payload)
        except Exception as exc:
            # Keep failures attributable and recoverable at individual-item granularity.
            print(f"Multi-row insert fallback: {type(exc).__name__}: {exc}")
            for item in chunk:
                try:
                    inserted_count += save_item(item)
                except Exception as item_exc:
                    error_count += 1
                    print(f"Insert error [{item['source_name']}]: {item_exc}")

    finished = utc_now()
    d1_query(
        """INSERT INTO pipeline_runs (id, started_at, finished_at, status, fetched_count, inserted_count, error_count, details)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [run_id, started, finished, "completed" if error_count == 0 else "completed_with_errors",
         fetched_count, inserted_count, error_count,
         json.dumps({"active_sources": len(active), "skipped_sources": skipped_count}, ensure_ascii=False)],
    )
    print(json.dumps({"run_id": run_id, "fetched": fetched_count, "inserted": inserted_count,
                      "errors": error_count, "skipped": skipped_count}, ensure_ascii=False))
    # Partial source outages must not block processing of successfully collected stories.
    # Fail only when every attempted source failed and no feed produced entries.
    return 1 if error_count > 0 and fetched_count == 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
