import re
import time
import logging
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import UserIsBlocked, InputUserDeactivated, PeerIdInvalid
from info import ADMINS
from database.ia_filterdb import get_search_results

logger = logging.getLogger(__name__)

# In-memory store for active requests: req_id -> dict
PENDING_REQUESTS = {}


def _clean_query(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    return cleaned[:100]


def build_not_found_markup(query_text: str):
    """Return 'Request Movie to Admin' button for user when movie is not in DB."""
    req_id = f"{int(time.time())}"
    PENDING_REQUESTS[req_id] = {"query": _clean_query(query_text)}
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📩 Request Movie to Admin", callback_data=f"reqmov:{req_id}")]
    ])


async def send_not_found_with_request(message, query_text: str):
    """Send 'Movie Not Found' message with Request button to the user."""
    clean_q = _clean_query(query_text)
    if not clean_q or len(clean_q) < 2:
        return
    # Double-check DB so we NEVER show request button if movie already exists
    files, _, _ = await get_search_results(clean_q.lower(), max_results=1, offset=0, filter=True)
    if files:
        return

    req_id = f"{message.chat.id}_{message.id}"
    PENDING_REQUESTS[req_id] = {
        "query": clean_q,
        "user_id": message.from_user.id if message.from_user else 0,
        "user_mention": message.from_user.mention if message.from_user else "User",
        "chat_title": message.chat.title if message.chat.title else "Private Chat",
    }

    text = (
        f"❌ <b>Movie Not Found in Database!</b>\n\n"
        f"🎬 <b>Searched:</b> <code>{clean_q}</code>\n\n"
        f"<i>Check spelling once, or tap the button below to send a direct request to Admin:</i>"
    )
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("📩 Request Admin to Upload", callback_data=f"reqmov:{req_id}")]
    ])
    await message.reply_text(
        text,
        reply_markup=markup,
        parse_mode=enums.ParseMode.HTML,
        reply_to_message_id=message.id,
    )


@Client.on_callback_query(filters.regex(r"^reqmov:"), group=-1)
async def handle_movie_request_cb(client, query):
    req_id = query.data.split(":", 1)[1]
    req_data = PENDING_REQUESTS.get(req_id)

    # Fallback if bot restarted after message was sent
    if not req_data:
        msg_text = query.message.text or ""
        m = re.search(r"Searched:\s*(.+)", msg_text)
        movie_name = m.group(1).strip() if m else "Unknown Movie"
        req_data = {
            "query": _clean_query(movie_name),
            "user_id": query.from_user.id,
            "user_mention": query.from_user.mention,
            "chat_title": query.message.chat.title or "Private Chat",
        }
        PENDING_REQUESTS[req_id] = req_data

    # Only the user who searched can click (in groups)
    owner_id = req_data.get("user_id", 0)
    if owner_id and query.from_user.id != owner_id:
        return await query.answer("Search for yourself to request a movie!", show_alert=True)

    if req_data.get("sent"):
        return await query.answer("✅ Your request is already sent to Admin!", show_alert=True)

    movie_name = req_data["query"]

    # Final DB check before alerting Admin (only alert if truly missing from DB)
    files, _, _ = await get_search_results(movie_name.lower(), max_results=1, offset=0, filter=True)
    if files:
        await query.message.edit_text(
            f"✅ <b>Good news!</b> <code>{movie_name}</code> is already available in our database.\n"
            f"Type <code>{movie_name}</code> again to get the files!",
            parse_mode=enums.ParseMode.HTML,
        )
        return await query.answer("Already available in database!")

    req_data["sent"] = True
    req_data["user_id"] = query.from_user.id
    req_data["user_mention"] = query.from_user.mention
    PENDING_REQUESTS[req_id] = req_data

    admin_text = (
        f"🚨 <b>NEW MOVIE REQUEST (Not in DB)</b> 🚨\n\n"
        f"🎬 <b>Movie Name:</b> <code>{movie_name}</code>\n"
        f"👤 <b>Requested By:</b> {query.from_user.mention} (<code>{query.from_user.id}</code>)\n"
        f"💬 <b>From:</b> {req_data.get('chat_title', 'Private Chat')}"
    )
    admin_markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Uploaded (Notify User)", callback_data=f"reqdone:{req_id}")],
        [InlineKeyboardButton("❌ Not Available", callback_data=f"reqrej:{req_id}")],
    ])

    sent_count = 0
    for admin_id in ADMINS:
        try:
            await client.send_message(
                chat_id=int(admin_id),
                text=admin_text,
                reply_markup=admin_markup,
                parse_mode=enums.ParseMode.HTML,
            )
            sent_count += 1
        except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
            pass
        except Exception as exc:
            logger.debug("Could not alert admin %s: %s", admin_id, exc)

    if sent_count > 0:
        await query.message.edit_text(
            f"✅ <b>Request Sent to Admin!</b>\n\n"
            f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n"
            f"🔔 You will get a message here once Admin uploads it.",
            parse_mode=enums.ParseMode.HTML,
        )
        await query.answer("Request sent directly to Admin!", show_alert=True)
    else:
        req_data["sent"] = False
        await query.answer("Admin has not started the bot in PM yet. Try again later.", show_alert=True)


@Client.on_callback_query(filters.regex(r"^reqdone:"), group=-1)
async def admin_mark_uploaded_cb(client, query):
    if query.from_user.id not in ADMINS and f"@{query.from_user.username}" not in ADMINS:
        return await query.answer("Only Admins can do this!", show_alert=True)

    req_id = query.data.split(":", 1)[1]
    req_data = PENDING_REQUESTS.pop(req_id, None)
    if not req_data:
        return await query.answer("Request already handled or expired.", show_alert=True)

    movie_name = req_data["query"]
    user_id = req_data["user_id"]

    try:
        await client.send_message(
            chat_id=user_id,
            text=(
                f"🎉 <b>Your Requested Movie is Uploaded!</b>\n\n"
                f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n\n"
                f"👉 Send <code>{movie_name}</code> here now to download it!"
            ),
            parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        pass

    await query.message.edit_text(
        f"✅ <b>Completed & User Notified!</b>\n\n"
        f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n"
        f"👤 <b>User:</b> {req_data.get('user_mention')} (<code>{user_id}</code>)",
        parse_mode=enums.ParseMode.HTML,
    )
    await query.answer("User has been notified!")


@Client.on_callback_query(filters.regex(r"^reqrej:"), group=-1)
async def admin_reject_request_cb(client, query):
    if query.from_user.id not in ADMINS and f"@{query.from_user.username}" not in ADMINS:
        return await query.answer("Only Admins can do this!", show_alert=True)

    req_id = query.data.split(":", 1)[1]
    req_data = PENDING_REQUESTS.pop(req_id, None)
    if not req_data:
        return await query.answer("Request already handled or expired.", show_alert=True)

    movie_name = req_data["query"]
    user_id = req_data["user_id"]

    try:
        await client.send_message(
            chat_id=user_id,
            text=(
                f"⚠️ <b>Movie Request Update</b>\n\n"
                f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n"
                f"Sorry, this movie is currently not available in good print/source."
            ),
            parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        pass

    await query.message.edit_text(
        f"❌ <b>Marked as Unavailable</b>\n\n"
        f"🎬 <b>Movie:</b> <code>{movie_name}</code>",
        parse_mode=enums.ParseMode.HTML,
    )
    await query.answer("User informed.")
