import re
import time
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME
from database.ia_filterdb import get_search_results

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
trending_col = mydb["trending_searches"]

_CACHE_MOVIES: list[str] = []
_CACHE_EXPIRES_AT: float = 0.0


def _clean_movie_title(query: str) -> str:
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in cleaned.split()]
    return " ".join(words)[:40]


async def record_successful_search(query: str):
    """Database nalli movie sikkidaga matra save maduththe (already verified in auto_filter)."""
    global _CACHE_EXPIRES_AT
    display_title = _clean_movie_title(query)
    if len(display_title) < 2:
        return

    norm_key = display_title.lower()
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
    _CACHE_EXPIRES_AT = 0.0  # Invalidate cache so next read gets fresh order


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
    _CACHE_EXPIRES_AT = now_ts + 30.0
    return _CACHE_MOVIES
