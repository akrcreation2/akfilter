import re
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME
from database.ia_filterdb import get_search_results

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
trending_col = mydb["trending_searches"]


def _clean_movie_title(query: str) -> str:
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in cleaned.split()]
    return " ".join(words)[:40]


async def _exists_in_media_db(movie_name: str) -> bool:
    """Verify at least 1 real file exists in Media DB for this movie name."""
    files, _, _ = await get_search_results(movie_name.lower(), max_results=1, offset=0, filter=True)
    return bool(files)


async def record_successful_search(query: str):
    """Record a search ONLY if matching files actually exist in Media DB."""
    display_title = _clean_movie_title(query)
    if len(display_title) < 2:
        return
    if not await _exists_in_media_db(display_title):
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


async def get_trending_and_recent_10() -> list[str]:
    """
    Return ONLY movies that exist in Media DB:
      - First 5: Top most-searched movies in DB
      - Next 5: Latest recently-searched movies in DB
    """
    # 1. Fetch candidates for Top 5 most searched
    top_cursor = trending_col.find({}).sort([("count", -1), ("last_searched_at", -1)]).limit(20)
    top_docs = await top_cursor.to_list(length=20)

    result = []
    seen_keys = set()
    stale_keys = []

    for d in top_docs:
        if len(result) >= 5:
            break
        title = d["title"]
        nkey = d["norm_key"]
        if await _exists_in_media_db(title):
            result.append(title)
            seen_keys.add(nkey)
        else:
            stale_keys.append(nkey)

    # 2. Fetch candidates for Next 5 most recent searches
    recent_cursor = (
        trending_col.find({"norm_key": {"$nin": list(seen_keys)}})
        .sort("last_searched_at", -1)
        .limit(20)
    )
    recent_docs = await recent_cursor.to_list(length=20)

    for d in recent_docs:
        if len(result) >= 10:
            break
        title = d["title"]
        nkey = d["norm_key"]
        if await _exists_in_media_db(title):
            result.append(title)
            seen_keys.add(nkey)
        else:
            stale_keys.append(nkey)

    # Clean up any deleted movies from trending collection
    if stale_keys:
        await trending_col.delete_many({"norm_key": {"$in": stale_keys}})

    return result[:10]
