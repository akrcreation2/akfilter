import motor.motor_asyncio
from datetime import datetime, timedelta, timezone
from info import DATABASE_URI, DATABASE_NAME

client = motor.motor_asyncio.AsyncIOMotorClient(DATABASE_URI)
mydb = client[DATABASE_NAME]
premium_col = mydb["premium_and_trials"]


def _utcnow():
    return datetime.now(timezone.utc)


def _to_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def ensure_first_day_trial(user_id: int) -> bool:
    """Grant 24-hour free trial if this user has never been registered in trial/premium DB."""
    user_id = int(user_id)
    existing = await premium_col.find_one({"user_id": user_id})
    if existing:
        return False
    now = _utcnow()
    await premium_col.insert_one({
        "user_id": user_id,
        "trial_started_at": now,
        "trial_expires_at": now + timedelta(hours=24),
        "trial_notified": False,
        "is_premium": False,
        "premium_expires_at": None,
        "premium_plan": None,
    })
    return True


async def add_premium_user(user_id: int, duration_seconds: int, plan_label: str):
    """Activate or extend premium for a user (no admin permissions granted)."""
    user_id = int(user_id)
    now = _utcnow()
    doc = await premium_col.find_one({"user_id": user_id})
    base_time = now
    if doc and doc.get("is_premium") and doc.get("premium_expires_at"):
        current_exp = _to_utc(doc["premium_expires_at"])
        if current_exp > now:
            base_time = current_exp

    expires_at = base_time + timedelta(seconds=duration_seconds)
    await premium_col.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "is_premium": True,
                "premium_expires_at": expires_at,
                "premium_plan": plan_label,
                "trial_notified": True,
            },
            "$setOnInsert": {
                "trial_started_at": now,
                "trial_expires_at": now,
            },
        },
        upsert=True,
    )
    return expires_at


async def remove_premium_user(user_id: int):
    """Remove premium status from user."""
    user_id = int(user_id)
    await premium_col.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "is_premium": False,
                "premium_expires_at": None,
                "premium_plan": None,
            }
        },
    )


async def has_free_access(user_id: int) -> bool:
    """Return True if user has active Premium OR active 1-day free trial (bypasses verification)."""
    user_id = int(user_id)
    now = _utcnow()
    doc = await premium_col.find_one({"user_id": user_id})

    # If user never existed in trial DB yet, auto-start their 24h free trial now
    if not doc:
        await ensure_first_day_trial(user_id)
        return True

    # 1. Check active Premium
    if doc.get("is_premium") and doc.get("premium_expires_at"):
        prem_exp = _to_utc(doc["premium_expires_at"])
        if prem_exp > now:
            return True
        # Auto-expire in DB immediately if time passed
        await remove_premium_user(user_id)

    # 2. Check active 1-Day Trial
    if doc.get("trial_expires_at"):
        trial_exp = _to_utc(doc["trial_expires_at"])
        if trial_exp > now:
            return True

    return False


async def get_user_access_status(user_id: int) -> dict:
    """Return full status dict for /myplan command."""
    user_id = int(user_id)
    now = _utcnow()
    doc = await premium_col.find_one({"user_id": user_id})
    if not doc:
        return {"status": "none", "expires_at": None, "plan": None}

    if doc.get("is_premium") and doc.get("premium_expires_at"):
        prem_exp = _to_utc(doc["premium_expires_at"])
        if prem_exp > now:
            return {"status": "premium", "expires_at": prem_exp, "plan": doc.get("premium_plan")}
        await remove_premium_user(user_id)

    if doc.get("trial_expires_at"):
        trial_exp = _to_utc(doc["trial_expires_at"])
        if trial_exp > now:
            return {"status": "trial", "expires_at": trial_exp, "plan": "1-Day Free Trial"}

    return {"status": "expired", "expires_at": None, "plan": None}


async def get_expired_trials_to_notify():
    """Find users whose 1-day trial just ended and haven't been notified yet."""
    now = _utcnow()
    cursor = premium_col.find({
        "is_premium": {"$ne": True},
        "trial_notified": False,
        "trial_expires_at": {"$lte": now},
    })
    return await cursor.to_list(length=500)


async def mark_trial_notified(user_id: int):
    await premium_col.update_one({"user_id": int(user_id)}, {"$set": {"trial_notified": True}})


async def get_expired_premiums():
    """Find users whose paid premium plan has expired."""
    now = _utcnow()
    cursor = premium_col.find({
        "is_premium": True,
        "premium_expires_at": {"$lte": now},
    })
    return await cursor.to_list(length=500)
