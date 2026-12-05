import re
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
trending_col = mydb["trending_searches"]

DEFAULT_MOVIES = [
    "KGF Chapter 2",
    "Kantara",
    "Pushpa 2",
    "Salaar",
    "Kalki 2898 AD",
    "Leo",
    "Jailer",
    "RRR",
    "Vikram",
    "Baahubali 2",
]


def _clean_movie_title(query: str) -> str:
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    words = [w if w.isupper() and len(w) <= 5 else w.capitalize() for w in cleaned.split()]
    return " ".join(words)[:40]


async def record_successful_search(query: str):
    """Database nalli movie sikkidaga matra search count & time save maduththe."""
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


async def get_trending_and_recent_10() -> list[str]:
    """Top 5 most-searched + Next 5 most-recent movies (total 10)."""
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

    for fallback in DEFAULT_MOVIES:
        if len(result) >= 10:
            break
        if fallback.lower() not in seen_keys:
            result.append(fallback)
            seen_keys.add(fallback.lower())

    return result[:10]
