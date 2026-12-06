import re
import time
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
trending_col = mydb["trending_searches"]

_CACHE_MOVIES: list[str] = []
_CACHE_EXPIRES_AT: float = 0.0

# Block generic language/quality/spam searches so they NEVER appear in trending list
BLOCKED_QUERIES = {
    "kannada", "kan", "english", "eng", "hindi", "hin", "tamil", "tam",
    "telugu", "tel", "malayalam", "mal", "dubbed", "dual", "multi",
    "movie", "movies", "film", "films", "new", "latest", "hd", "full",
    "480p", "720p", "1080p", "2160p", "4k", "hevc", "av1", "webrip",
    "webdl", "hdrip", "cam", "series", "episode", "season", "all",
}


def extract_clean_movie_name(raw_file_name: str, fallback_query: str = "") -> str:
    """
    Extract clean movie title (with year if present) from actual DB file_name.
    Example:
      'RajaHuli.2013.Kannada.720p.WEB-DL.mkv' -> 'RajaHuli (2013)'
      '(458.94 MB) RajaHuli (2013) Kan' -> 'RajaHuli (2013)'
    """
    name = raw_file_name or fallback_query or ""
    # Remove leading size tags like (458.94 MB) or [1.2 GB]
    name = re.sub(r"^[\(\[][\d\.]+\s*(?:MB|GB|KB)[\)\]]\s*", "", name, flags=re.IGNORECASE)
    # Remove file extension
    name = re.sub(r"\.(mkv|mp4|avi|mov|webm|flv|m4v|srt|zip|rar)$", "", name, flags=re.IGNORECASE)
    # Remove @usernames or website tags
    name = re.sub(r"@\w+|www\.[^\s]+", " ", name)
    # Replace dots, underscores, brackets with spaces
    name = re.sub(r"[._\[\]]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()

    # Check if a 4-digit release year exists (1950-2029)
    year_match = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", name)
    year_str = ""
    if year_match:
        year_str = f" ({year_match.group(1)})"
        # Take everything BEFORE the year as the clean movie title
        title_part = name[:year_match.start()].strip(" -–—(:")
    else:
        # Cut off at technical/language tags if no year is present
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

    # Keep natural casing from file if mixed-case, else Title Case
    if title_part.islower():
        words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in title_part.split()]
        title_part = " ".join(words)

    final_title = f"{title_part[:32].strip()}{year_str}"
    return final_title[:40]


async def record_successful_search(query: str, matched_files=None):
    """Record clean DB movie title ONLY when a real movie (not language/tag) is searched."""
    global _CACHE_EXPIRES_AT
    q_clean = re.sub(r"\s+", " ", (query or "").strip()).lower()
    if len(q_clean) < 2:
        return

    # Ignore pure language/quality queries like "kannada", "tamil", "1080p"
    tokens = [t for t in re.split(r"\W+", q_clean) if t]
    if not tokens or all(t in BLOCKED_QUERIES for t in tokens):
        return

    if not matched_files:
        return

    first_file = matched_files[0]
    raw_fname = getattr(first_file, "file_name", "") or ""
    display_title = extract_clean_movie_name(raw_fname, query)
    if len(display_title) < 2 or display_title.lower() in BLOCKED_QUERIES:
        return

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
    """Instant cached read (< 5ms): Top 5 most-searched + Next 5 most-recent DB movies."""
    global _CACHE_MOVIES, _CACHE_EXPIRES_AT
    now_ts = time.monotonic()
    if _CACHE_MOVIES and now_ts < _CACHE_EXPIRES_AT:
        return _CACHE_MOVIES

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

    _CACHE_MOVIES = result[:10]
    _CACHE_EXPIRES_AT = now_ts + 20.0
    return _CACHE_MOVIES
