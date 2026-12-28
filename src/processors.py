"""Deterministic editorial preparation helpers; no external AI key required."""
from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from datetime import datetime, timezone

ARABIC_TO_PERSIAN = str.maketrans({"ي":"ی","ك":"ک","ۀ":"ه","ة":"ه"})
URGENT_TERMS = ("فوری", "فوت", "درگذشت", "زلزله", "سیل", "انفجار", "حمله", "آتش‌سوزی", "هشدار", "تعطیلی", "لغو")
IMPORTANT_TERMS = ("دولت", "رئیس‌جمهور", "مجلس", "بانک مرکزی", "قیمت", "بودجه", "انتخابات", "وزیر", "امنیت", "نفت")


def normalize_fa(value: str) -> str:
    value = (value or "").translate(ARABIC_TO_PERSIAN)
    value = re.sub(r"[\u064B-\u065F\u0670]", "", value)
    value = re.sub(r"[ـ\u200c]+", " ", value)
    return re.sub(r"\s+", " ", value).strip().lower()


def plain_text(value: str) -> str:
    value = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", value or "", flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def media_kinds(media_json: str | list | None) -> list[str]:
    import json
    if isinstance(media_json, str):
        try:
            media = json.loads(media_json or "[]")
        except json.JSONDecodeError:
            media = []
    else:
        media = media_json or []
    kinds = set()
    for item in media:
        mime = (item.get("type") or "").lower()
        url = (item.get("url") or "").lower().split("?")[0]
        if mime.startswith("video/") or url.endswith((".mp4", ".m3u8", ".webm", ".mov")):
            kinds.add("video")
        elif mime.startswith("audio/") or url.endswith((".mp3", ".m4a", ".ogg", ".wav")):
            kinds.add("audio")
        elif mime.startswith("image/") or url.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            kinds.add("image")
        elif mime:
            kinds.add("file")
    return sorted(kinds)


def importance_score(title: str, content: str = "", source_count: int = 1, published_at: str | None = None) -> float:
    text = normalize_fa(title + " " + content)
    score = 0.25
    score += min(max(source_count - 1, 0) * 0.08, 0.24)
    if any(term in text for term in URGENT_TERMS):
        score += 0.28
    if any(term in text for term in IMPORTANT_TERMS):
        score += 0.15
    if published_at:
        try:
            dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_hours = max(0.0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600)
            score += max(0.0, 0.08 * (1 - age_hours / 48))
        except ValueError:
            pass
    return round(min(score, 1.0), 3)


def make_tags(title: str, category: str | None = None) -> list[str]:
    text = normalize_fa(title)
    candidates = []
    if category:
        candidates.append(category)
    for term in ("ایران", "تهران", "اقتصاد", "سیاست", "ورزش", "سلامت", "فناوری", "جهان", "آشپزی", "حوادث", "آموزش"):
        if term in text:
            candidates.append(term)
    result = []
    for item in candidates:
        tag = re.sub(r"[^\wآ-ی]+", "", normalize_fa(item))
        if tag and tag not in result:
            result.append(tag)
    return result[:5]


def is_non_news_item(title: str, url: str = "", content: str = "") -> bool:
    """Identify obvious category pages and non-news utilities without topic bias."""
    title_n = normalize_fa(title).strip(" -:|")
    exact_categories = {"خودرو", "خودروها", "خودرو و حمل و نقل", "گوشی", "موبایل", "تلفن همراه", "قیمت گوشی", "فال", "فال روزانه", "فال حافظ", "سرگرمی", "آگهی", "نیازمندی", "فروشگاه", "محصولات", "خرید و فروش", "جدول", "آب و هوا"}
    if title_n in {normalize_fa(x) for x in exact_categories}:
        return True
    if re.match(r"^(?:فال(?: امروز| روزانه| حافظ)?|طالع بینی|horoscope)\b", title_n, re.I):
        return True
    from urllib.parse import unquote, urlsplit
    segments = [re.sub(r"[-_]+", " ", x).strip() for x in unquote(urlsplit(url).path).casefold().split("/") if x]
    blocked = {"car", "cars", "automobile", "auto", "mobile", "mobiles", "phone", "phones", "horoscope", "fortune", "entertainment", "classifieds", "shop", "store", "خودرو", "خودروها", "گوشی", "موبایل", "تلفن همراه", "فال", "سرگرمی", "آگهی", "نیازمندی", "فروشگاه"}
    # Do not discard actual reports merely because they live in a car/mobile
    # section; only reject the category landing URL itself.
    return bool(segments and segments[-1] in blocked)


def duplicate_similarity(a: dict, b: dict) -> float:
    if a.get("canonical_url") and a.get("canonical_url") == b.get("canonical_url"):
        return 1.0
    if a.get("content_hash") and a.get("content_hash") == b.get("content_hash"):
        return 1.0
    left = normalize_fa(a.get("title", ""))
    right = normalize_fa(b.get("title", ""))
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def cluster_duplicates(items: list[dict], threshold: float = 0.88) -> list[list[dict]]:
    """Greedy title/url clustering; keeps every source record in its story cluster."""
    clusters: list[list[dict]] = []
    for item in items:
        match = None
        for cluster in clusters:
            if any(duplicate_similarity(item, existing) >= threshold for existing in cluster):
                match = cluster
                break
        if match is None:
            clusters.append([item])
        else:
            match.append(item)
    return clusters


def interleave_sources(items: list[dict], per_source_streak: int = 1) -> list[dict]:
    """Round-robin by source after recency sort to avoid long runs from one publisher."""
    ordered = sorted(items, key=lambda x: x.get("published_at") or x.get("fetched_at") or "", reverse=True)
    queues: dict[str, list[dict]] = {}
    for item in ordered:
        queues.setdefault(item.get("source_id") or item.get("source_name") or "unknown", []).append(item)
    result = []
    last_source = None
    streak = 0
    while any(queues.values()):
        candidates = [key for key, queue in queues.items() if queue and (key != last_source or streak < per_source_streak)]
        if not candidates:
            candidates = [key for key, queue in queues.items() if queue]
        key = max(candidates, key=lambda k: queues[k][0].get("published_at") or queues[k][0].get("fetched_at") or "")
        item = queues[key].pop(0)
        result.append(item)
        streak = streak + 1 if key == last_source else 1
        last_source = key
    return result


def editorial_record(cluster: list[dict]) -> dict:
    newest = max(cluster, key=lambda x: x.get("published_at") or x.get("fetched_at") or "")
    sources = sorted({x.get("source_name", "") for x in cluster if x.get("source_name")})
    media = sorted({kind for x in cluster for kind in media_kinds(x.get("media_json"))})
    content = max((plain_text(x.get("content", "")) for x in cluster), key=len, default="")
    title = plain_text(newest.get("title", ""))
    return {
        "title": title,
        "summary": content[:420],
        "body": content,
        "source_names": sources,
        "source_count": len(sources),
        "published_at": newest.get("published_at") or newest.get("fetched_at"),
        "importance": importance_score(title, content, len(sources), newest.get("published_at")),
        "hashtags": make_tags(title),
        "media_types": media,
        "raw_item_ids": [x.get("id") for x in cluster if x.get("id")],
        "status": "pending-editorial-review",
    }
