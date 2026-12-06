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
    """
    Extract pure movie title ONLY (NO year, NO channel tags like SKS/Santhe).
    Examples:
      'SKS KGF : Chapter 1 (2018).mkv' -> 'KGF Chapter 1'
      'Santhe Bigg Boss.mp4' -> 'Bigg Boss'
      'RajaHuli (2013) Kan.mkv' -> 'RajaHuli'
    """
    name = raw_file_name or fallback_query or ""
    # Remove leading file size tags like (458.94 MB) or [1.2 GB]
    name = re.sub(r"^[\(\[][\d\.]+\s*(?:MB|GB|KB)[\)\]]\s*", "", name, flags=re.IGNORECASE)
    # Remove file extension
    name = re.sub(r"\.(mkv|mp4|avi|mov|webm|flv|m4v|srt|zip|rar)$", "", name, flags=re.IGNORECASE)
    # Remove @usernames or website links
    name = re.sub(r"@\w+|www\.[^\s]+", " ", name)
    # Remove channel/uploader prefixes at the start (SKS, Santhe, Cini Santhe, etc.)
    name = re.sub(
        r"^(?:cini\s*santhe|santhe|sks|knmlpro2|knml|renamed\s*by)\s*[-:|–—]*\s*",
        "",
        name,
        flags=re.IGNORECASE,
    )
    # Replace dots, underscores, brackets, colons with spaces
    name = re.sub(r"[._\[\]:]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()

    # Cut off at release year (1950-2029) so year is NEVER included
    year_match = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", name)
    if year_match:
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

    # Strip any remaining year in parentheses just in case
    title_part = re.sub(r"\(\s*\d{4}\s*\)", "", title_part)
    title_part = re.sub(r"\s+", " ", title_part).strip(" -–—():")

    if len(title_part) < 2:
        title_part = re.sub(r"\(\s*\d{4}\s*\)", "", fallback_query or "").strip()
        title_part = re.sub(r"\s+", " ", title_part).strip()

    if title_part.islower():
        words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in title_part.split()]
        title_part = " ".join(words)

    return title_part[:35].strip()


async def record_successful_search(query: str, matched_files=None):
    """Record pure movie title ONLY when a real movie is searched."""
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
    norm_key = display_title.lower().strip()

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
    Returns up to 10 pure movie names (NO years, NO SKS/Santhe prefixes):
      - 1..5: Top 5 most-searched movies
      - 6..10: Latest 5 recently-searched movies
    """
    global _CACHE_MOVIES, _CACHE_EXPIRES_AT
    now_ts = time.monotonic()
    if _CACHE_MOVIES and now_ts < _CACHE_EXPIRES_AT:
        return _CACHE_MOVIES

    await trending_col.delete_many({"norm_key": {"$in": list(BLOCKED_QUERIES)}})

    top_cursor = trending_col.find({}).sort([("count", -1), ("last_searched_at", -1)]).limit(5)
    top_docs = await top_cursor.to_list(length=5)
    result = []
    seen_keys = set()

    for d in top_docs:
        clean_t = extract_clean_movie_name(d["title"])
        nkey = clean_t.lower()
        if len(nkey) >= 2 and nkey not in BLOCKED_QUERIES and nkey not in seen_keys:
            result.append(clean_t)
            seen_keys.add(nkey)

    recent_cursor = trending_col.find({}).sort("last_searched_at", -1).limit(15)
    recent_docs = await recent_cursor.to_list(length=15)
    for d in recent_docs:
        if len(result) >= 10:
            break
        clean_t = extract_clean_movie_name(d["title"])
        nkey = clean_t.lower()
        if len(nkey) >= 2 and nkey not in BLOCKED_QUERIES and nkey not in seen_keys:
            result.append(clean_t)
            seen_keys.add(nkey)

    if len(result) < 10:
        try:
            async for doc in Media.find().sort("$natural", -1).limit(40):
                clean_t = extract_clean_movie_name(getattr(doc, "file_name", ""))
                nkey = clean_t.lower()
                if len(nkey) >= 2 and nkey not in BLOCKED_QUERIES and nkey not in seen_keys:
                    result.append(clean_t)
                    seen_keys.add(nkey)
                    if len(result) >= 10:
                        break
        except Exception:
            pass

    _CACHE_MOVIES = result[:10]
    _CACHE_EXPIRES_AT = now_ts + 10.0
    return _CACHE_MOVIES
