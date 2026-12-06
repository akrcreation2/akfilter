import re
import time
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME
from database.ia_filterdb import Media

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
trending_col = mydb["trending_searches"]

_CACHE_MOVIES: list[str] = []
_CACHE_EXPIRES_AT: float = 0.0

BLOCKED_QUERIES = {
    "kannada", "kan", "english", "eng", "hindi", "hin", "tamil", "tam",
    "telugu", "tel", "malayalam", "mal", "dubbed", "dual", "multi",
    "movie", "movies", "film", "films", "new", "latest", "hd", "full",
    "480p", "720p", "1080p", "2160p", "4k", "hevc", "av1", "webrip",
    "webdl", "hdrip", "cam", "series", "episode", "season", "all",
}


def extract_clean_movie_name(raw_file_name: str, fallback_query: str = "") -> str:
    """Extract clean movie title + year from actual DB file_name."""
    name = raw_file_name or fallback_query or ""
    name = re.sub(r"^[\(\[][\d\.]+\s*(?:MB|GB|KB)[\)\]]\s*", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\.(mkv|mp4|avi|mov|webm|flv|m4v|srt|zip|rar)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"@\w+|www\.[^\s]+", " ", name)
    name = re.sub(r"[._\[\]]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()

    year_match = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", name)
    year_str = ""
    if year_match:
        year_str = f" ({year_match.group(1)})"
        title_part = name[:year_match.start()].strip(" -–—(:")
    else:
        cut_match = re.search(
            r"\b(480p|720p|1080p|2160p|4k|hdr|hevc|av1|x264|x265|h264|h265|"
            r"web-?dl|webrip|hdrip|bluray|brrip|dvdrip|camrip|predvd|"
            r"kannada|kan|hindi|hin|tamil|tam|telugu|tel|malayalam|mal|english|eng|"
            r"dual|multi|esub|msub|aac|dd5|ac3)\b",
            name,
            flags=re.IGNORECASE,
        )
        title_part = name[:cut_match.start()].strip(" -–—(:") if cut_match else name

    title_part = re.sub(r"\s+", " ", title_part).strip(" -–—():")
    if len(title_part) < 2:
        title_part = re.sub(r"\s+", " ", fallback_query).strip()

    if title_part.islower():
        words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in title_part.split()]
        title_part = " ".join(words)

    final_title = f"{title_part[:32].strip()}{year_str}"
    return final_title[:40]


async def record_successful_search(query: str, matched_files=None):
    """Record clean DB movie title ONLY when a real movie is searched."""
    global _CACHE_EXPIRES_AT
    q_clean = re.sub(r"\s+", " ", (query or "").strip()).lower()
    if len(q_clean) < 2:
        return

    tokens = [t for t in re.split(r"\W+", q_clean) if t]
    if not tokens or all(t in BLOCKED_QUERIES for t in tokens):
        return

    if not matched_files:
        return

    first_file = matched_files[0]
    raw_fname = getattr(first_file, "file_name", "") or ""
    display_title = extract_clean_movie_name(raw_fname, query)
    norm_key = re.sub(r"\(\d{4}\)", "", display_title).strip().lower()

    if len(norm_key) < 2 or norm_key in BLOCKED_QUERIES:
        return

    now = datetime.now(timezone.utc)
    await trending_col.update_one(
        {"norm_key": norm_key},
        {
            "$set": {
                "title": display_title,
                "last_searched_at": now,
            },
            "$inc": {"count": 1},
        },
        upsert=True,
    )
    _CACHE_EXPIRES_AT = 0.0


async def get_trending_and_recent_10() -> list[str]:
    """
    Always returns up to 10 REAL movies from your DB:
      - 1..5: Top 5 most-searched movies
      - 6..10: Latest 5 recently-searched movies
      - Fills remaining slots from latest real files in Media DB so list is NEVER empty!
    """
    global _CACHE_MOVIES, _CACHE_EXPIRES_AT
    now_ts = time.monotonic()
    if _CACHE_MOVIES and now_ts < _CACHE_EXPIRES_AT:
        return _CACHE_MOVIES

    await trending_col.delete_many({"norm_key": {"$in": list(BLOCKED_QUERIES)}})

    top_cursor = trending_col.find({}).sort([("count", -1), ("last_searched_at", -1)]).limit(5)
    top_docs = await top_cursor.to_list(length=5)
    result = [d["title"] for d in top_docs]
    seen_keys = {d["norm_key"] for d in top_docs}

    recent_cursor = (
        trending_col.find({"norm_key": {"$nin": list(seen_keys)}})
        .sort("last_searched_at", -1)
        .limit(5)
    )
    recent_docs = await recent_cursor.to_list(length=5)
    for d in recent_docs:
        result.append(d["title"])
        seen_keys.add(d["norm_key"])

    # If fewer than 10 searches exist yet, pull real movie titles directly from your Media DB
    if len(result) < 10:
        try:
            async for doc in Media.find().sort("$natural", -1).limit(40):
                clean_title = extract_clean_movie_name(getattr(doc, "file_name", ""))
                nkey = re.sub(r"\(\d{4}\)", "", clean_title).strip().lower()
                if len(nkey) >= 2 and nkey not in BLOCKED_QUERIES and nkey not in seen_keys:
                    result.append(clean_title)
                    seen_keys.add(nkey)
                    if len(result) >= 10:
                        break
        except Exception:
            pass

    _CACHE_MOVIES = result[:10]
    _CACHE_EXPIRES_AT = now_ts + 10.0
    return _CACHE_MOVIES
