import re
import html
import motor.motor_asyncio
from datetime import datetime, timezone
from info import DATABASE_URI, DATABASE_NAME

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
bookmark_col = mydb["movie_bookmarks"]


def _normalize(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", str(text or ""))
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[^\w\s]", " ", cleaned.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


async def add_bookmark(user_id: int, movie_name: str) -> str:
    """Save a movie bookmark in MongoDB. Returns 'added' or 'exists'."""
    user_id = int(user_id)
    display_name = re.sub(r"\s+", " ", movie_name.strip())[:100]
    norm_name = _normalize(display_name)
    if not norm_name:
        return "invalid"

    existing = await bookmark_col.find_one({
        "user_id": user_id,
        "norm_name": norm_name,
        "notified": False,
    })
    if existing:
        return "exists"

    await bookmark_col.insert_one({
        "user_id": user_id,
        "movie_name": display_name,
        "norm_name": norm_name,
        "notified": False,
        "created_at": datetime.now(timezone.utc),
    })
    return "added"


async def get_user_bookmarks(user_id: int):
    cursor = bookmark_col.find({"user_id": int(user_id), "notified": False}).sort("created_at", -1)
    return await cursor.to_list(length=50)


async def remove_bookmark(user_id: int, norm_name: str) -> bool:
    res = await bookmark_col.delete_many({
        "user_id": int(user_id),
        "norm_name": _normalize(norm_name),
        "notified": False,
    })
    return res.deleted_count > 0


async def find_and_consume_matching_bookmarks(file_name: str, caption: str = ""):
    """Match newly indexed media against active bookmarks and mark them notified."""
    haystack = _normalize(f"{caption or ''} {file_name or ''}")
    if not haystack:
        return []

    cursor = bookmark_col.find({"notified": False})
    active = await cursor.to_list(length=2000)
    matched = []
    matched_ids = []

    for doc in active:
        tokens = [t for t in doc.get("norm_name", "").split() if len(t) >= 2]
        if not tokens:
            continue
        # Every significant word of the bookmarked movie must appear in the uploaded file/caption
        if all(re.search(rf"\b{re.escape(tok)}\b", haystack) for tok in tokens):
            matched.append(doc)
            matched_ids.append(doc["_id"])

    if matched_ids:
        await bookmark_col.update_many(
            {"_id": {"$in": matched_ids}},
            {"$set": {"notified": True, "notified_at": datetime.now(timezone.utc)}},
        )
    return matched
