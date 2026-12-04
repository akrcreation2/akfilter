import re
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import UserIsBlocked, InputUserDeactivated, PeerIdInvalid
from info import ADMINS, LOG_CHANNEL
from utils import temp
from database.premium_db import (
    add_premium_user,
    remove_premium_user,
    get_user_access_status,
    get_expired_trials_to_notify,
    mark_trial_notified,
    get_expired_premiums,
)

logger = logging.getLogger(__name__)

# Replace with your admin Telegram contact link (e.g., "https://t.me/YourUsername")
ADMIN_CONTACT_URL = "http://t.me/Cini_Santhe_Owner_Bot"

IST = timezone(timedelta(hours=5, minutes=30))

PLANS_TEXT = """💎 <b>PREMIUM MEMBERSHIP PLANS</b> 💎

Unlock <b>Direct Access</b> with <b>Zero Verification Links</b> & <b>No Ads</b>!

┌  ⚡ <b>1 Month</b>   —  <b>₹30</b>
├  🔥 <b>3 Months</b>  —  <b>₹80</b>
├  ⭐ <b>6 Months</b>  —  <b>₹160</b>
├  👑 <b>9 Months</b>  —  <b>₹250</b>
└  🏆 <b>12 Months</b> —  <b>₹300</b>

<b>How to Buy?</b>
1. Tap <b>"💬 Contact Admin to Buy"</b> below.
2. Send your User ID: <code>{}</code> & chosen plan.
3. Once activated, enjoy instant movies with zero verification!

<i>Don't want to buy? You can still use the free 24-hour verification link option anytime.</i>"""


def _plans_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Contact Admin to Buy", url=ADMIN_CONTACT_URL)],
        [InlineKeyboardButton("📊 Check My Plan", callback_data="check_my_plan")],
    ])


def _parse_duration(raw: str):
    """Parse '3month', '12 hour', '7day', '1year' into (seconds, clean_label)."""
    cleaned = raw.strip().lower()
    match = re.match(r"^(\d+)\s*(h|hr|hrs|hour|hours|d|day|days|m|mo|mon|month|months|y|yr|yrs|year|years)$", cleaned)
    if not match:
        return None, None
    amount = int(match.group(1))
    unit = match.group(2)
    if amount <= 0:
        return None, None

    if unit.startswith("h"):
        return amount * 3600, f"{amount} Hour(s)"
    elif unit.startswith("d"):
        return amount * 86400, f"{amount} Day(s)"
    elif unit.startswith("m"):
        return amount * 30 * 86400, f"{amount} Month(s)"
    elif unit.startswith("y"):
        return amount * 365 * 86400, f"{amount} Year(s)"
    return None, None


def _format_ist(dt):
    if not dt:
        return "N/A"
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


@Client.on_message(filters.command(["primeum", "premium"]) & filters.user(ADMINS))
async def grant_premium_cmd(client, message):
    """Admin command: /primeum 123456789, 3month"""
    raw_args = message.text.split(None, 1)
    if len(raw_args) < 2:
        return await message.reply_text(
            "<b>Usage:</b>\n"
            "<code>/primeum 123456789, 3month</code>\n\n"
            "<b>Supported units:</b> <code>hour</code>, <code>day</code>, <code>month</code>, <code>year</code>\n"
            "<i>Examples: 12hour, 7day, 1month, 3month, 1year</i>",
            parse_mode=enums.ParseMode.HTML,
        )

    # Support both comma-separated and space-separated arguments
    parts = [p.strip() for p in re.split(r"[,\s]+", raw_args[1].strip(), maxsplit=1) if p.strip()]
    if len(parts) < 2:
        return await message.reply_text(
            "❌ Invalid format.\nUse: <code>/primeum 123456789, 3month</code>",
            parse_mode=enums.ParseMode.HTML,
        )

    user_part = parts[0].strip("'\"")
    duration_part = parts[1].strip("'\"")

    if not user_part.isdigit():
        return await message.reply_text("❌ User ID must be numeric. Example: <code>/primeum 123456789, 3month</code>", parse_mode=enums.ParseMode.HTML)

    target_user_id = int(user_part)
    seconds, label = _parse_duration(duration_part)
    if not seconds:
        return await message.reply_text(
            "❌ Invalid duration.\nUse: <code>hour</code>, <code>day</code>, <code>month</code>, or <code>year</code> (e.g., <code>3month</code>, <code>24hour</code>).",
            parse_mode=enums.ParseMode.HTML,
        )

    expires_at = await add_premium_user(target_user_id, seconds, label)
    exp_str = _format_ist(expires_at)

    await message.reply_text(
        f"✅ <b>Premium Activated!</b>\n\n"
        f"👤 <b>User ID:</b> <code>{target_user_id}</code>\n"
        f"⏳ <b>Duration:</b> {label}\n"
        f"📅 <b>Expires On:</b> {exp_str}\n"
        f"🔒 <b>Permissions:</b> Verification bypassed (No Admin access)",
        parse_mode=enums.ParseMode.HTML,
    )

    # Notify the user in PM
    try:
        await client.send_message(
            chat_id=target_user_id,
            text=(
                f"🎉 <b>Congratulations! Your Premium Membership is Active!</b>\n\n"
                f"⏳ <b>Plan Duration:</b> {label}\n"
                f"📅 <b>Valid Until:</b> {exp_str}\n\n"
                f"✨ You now have <b>unlimited direct access</b> with <b>zero verification links</b>!"
            ),
            parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        pass


@Client.on_message(filters.command(["remove_premium", "delpremium"]) & filters.user(ADMINS))
async def revoke_premium_cmd(client, message):
    if len(message.command) < 2 or not message.command[1].strip().isdigit():
        return await message.reply_text("Usage: <code>/remove_premium 123456789</code>", parse_mode=enums.ParseMode.HTML)
    target_id = int(message.command[1].strip())
    await remove_premium_user(target_id)
    await message.reply_text(f"✅ Premium removed for user <code>{target_id}</code>.", parse_mode=enums.ParseMode.HTML)


@Client.on_message(filters.command(["plans", "buy", "membership"]) & filters.private)
async def show_plans_cmd(client, message):
    await message.reply_text(
        PLANS_TEXT.format(message.from_user.id),
        reply_markup=_plans_keyboard(),
        parse_mode=enums.ParseMode.HTML,
        disable_web_page_preview=True,
    )


@Client.on_message(filters.command(["myplan", "plan"]) & filters.private)
async def my_plan_cmd(client, message):
    info = await get_user_access_status(message.from_user.id)
    status = info["status"]
    if status == "premium":
        text = (
            f"👑 <b>Active Plan:</b> Premium ({info['plan']})\n"
            f"📅 <b>Expires On:</b> {_format_ist(info['expires_at'])}\n"
            f"✅ <b>Verification:</b> Not Required"
        )
    elif status == "trial":
        text = (
            f"🎁 <b>Active Plan:</b> 1-Day Free Trial\n"
            f"📅 <b>Trial Ends On:</b> {_format_ist(info['expires_at'])}\n"
            f"✅ <b>Verification:</b> Not Required during trial"
        )
    else:
        text = (
            f"ℹ️ <b>Active Plan:</b> Free Tier (24h Verification Mode)\n\n"
            f"Upgrade to Premium for instant downloads without verification links!"
        )
    await message.reply_text(text, reply_markup=_plans_keyboard(), parse_mode=enums.ParseMode.HTML)


@Client.on_callback_query(filters.regex(r"^buy_premium$"))
async def buy_premium_cb(client, query):
    await query.message.reply_text(
        PLANS_TEXT.format(query.from_user.id),
        reply_markup=_plans_keyboard(),
        parse_mode=enums.ParseMode.HTML,
        disable_web_page_preview=True,
    )
    await query.answer()


@Client.on_callback_query(filters.regex(r"^check_my_plan$"))
async def check_my_plan_cb(client, query):
    info = await get_user_access_status(query.from_user.id)
    if info["status"] == "premium":
        msg = f"👑 Premium ({info['plan']}) • Valid till {_format_ist(info['expires_at'])}"
    elif info["status"] == "trial":
        msg = f"🎁 1-Day Free Trial • Ends {_format_ist(info['expires_at'])}"
    else:
        msg = "ℹ️ No active Premium plan. Tap 'Contact Admin to Buy' or use 24h verification."
    await query.answer(msg[:200], show_alert=True)


# --- Background Watcher: Auto-Notify Trial Over & Auto-Remove Expired Premium ---
_watcher_started = False


async def _expiry_watcher_loop(client: Client):
    await asyncio.sleep(15)
    while True:
        try:
            # 1. Notify users whose 1-day free trial just finished
            expired_trials = await get_expired_trials_to_notify()
            for doc in expired_trials:
                uid = doc["user_id"]
                await mark_trial_notified(uid)
                try:
                    await client.send_message(
                        chat_id=uid,
                        text=(
                            "⏳ <b>Your 1-Day Free Trial is Over!</b>\n\n"
                            "If you want uninterrupted access without verification links, "
                            "<b>Buy Premium</b> below — otherwise, you can continue using our "
                            "<b>24-hour free verification link</b> option anytime."
                        ),
                        reply_markup=InlineKeyboardMarkup([
                            [InlineKeyboardButton("💎 Buy Premium Plans", callback_data="buy_premium")],
                            [InlineKeyboardButton("💬 Contact Admin", url=ADMIN_CONTACT_URL)],
                        ]),
                        parse_mode=enums.ParseMode.HTML,
                    )
                except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
                    pass
                except Exception as exc:
                    logger.debug("Trial expiry notify skipped for %s: %s", uid, exc)

            # 2. Auto-remove expired Premium memberships & notify users
            expired_prems = await get_expired_premiums()
            for doc in expired_prems:
                uid = doc["user_id"]
                old_plan = doc.get("premium_plan") or "Premium"
                await remove_premium_user(uid)
                try:
                    await client.send_message(
                        chat_id=uid,
                        text=(
                            f"⚠️ <b>Your Premium Plan ({old_plan}) Has Expired!</b>\n\n"
                            f"Your account has been switched back to the free tier. "
                            f"You can renew your membership below or use the <b>24-hour verification</b> option."
                        ),
                        reply_markup=InlineKeyboardMarkup([
                            [InlineKeyboardButton("💎 Renew Premium", callback_data="buy_premium")],
                            [InlineKeyboardButton("💬 Contact Admin", url=ADMIN_CONTACT_URL)],
                        ]),
                        parse_mode=enums.ParseMode.HTML,
                    )
                except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
                    pass
                except Exception as exc:
                    logger.debug("Premium expiry notify skipped for %s: %s", uid, exc)
        except Exception as e:
            logger.error("Expiry watcher error: %s", e)

        await asyncio.sleep(60)


@Client.on_message(filters.all, group=-99)
async def _start_watcher_once(client, message):
    global _watcher_started
    if not _watcher_started:
        _watcher_started = True
        asyncio.create_task(_expiry_watcher_loop(client))
    message.continue_propagation()
