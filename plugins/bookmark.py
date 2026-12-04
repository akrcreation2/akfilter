import logging
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.errors import UserIsBlocked, InputUserDeactivated, PeerIdInvalid
from database.ia_filterdb import get_search_results
from database.bookmark_db import (
    add_bookmark,
    get_user_bookmarks,
    remove_bookmark,
    find_and_consume_matching_bookmarks,
)

logger = logging.getLogger(__name__)


@Client.on_message(filters.command(["bookmark", "bm"]), group=-1)
async def bookmark_movie_cmd(client, message):
    if not message.from_user:
        return
    parts = message.text.split(None, 1)
    if len(parts) < 2 or len(parts[1].strip()) < 2:
        return await message.reply_text(
            "🔖 <b>How to Bookmark an Upcoming Movie:</b>\n\n"
            "Type <code>/bookmark Movie Name</code>\n"
            "<i>Example:</i> <code>/bookmark Ramayana</code>\n\n"
            "As soon as we upload that movie to our database, you will receive an automatic alert here!",
            parse_mode=enums.ParseMode.HTML,
        )

    movie_name = parts[1].strip()[:100]

    # Check if movie already exists in the bot database
    files, _, _ = await get_search_results(movie_name.lower(), max_results=1, offset=0, filter=True)
    if files:
        return await message.reply_text(
            f"✅ <b>Good News!</b> <code>{movie_name}</code> is already available in our database!\n\n"
            f"👉 Send <code>{movie_name}</code> here now to get the files.",
            parse_mode=enums.ParseMode.HTML,
        )

    status = await add_bookmark(message.from_user.id, movie_name)
    if status == "exists":
        return await message.reply_text(
            f"🔖 <code>{movie_name}</code> is already in your bookmark list!\n"
            f"We will notify you automatically once it is uploaded.",
            parse_mode=enums.ParseMode.HTML,
        )

    await message.reply_text(
        f"🔖 <b>Bookmark Saved!</b>\n\n"
        f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n"
        f"🔔 You will receive an automatic notification here as soon as this movie becomes available in our database!",
        parse_mode=enums.ParseMode.HTML,
    )


@Client.on_message(filters.command(["bookmarks", "mybookmarks"]), group=-1)
async def list_bookmarks_cmd(client, message):
    if not message.from_user:
        return
    items = await get_user_bookmarks(message.from_user.id)
    if not items:
        return await message.reply_text(
            "📭 <b>You have no active movie bookmarks.</b>\n\n"
            "Use <code>/bookmark Movie Name</code> to get notified when an upcoming movie is uploaded!",
            parse_mode=enums.ParseMode.HTML,
        )

    lines = ["🔖 <b>Your Active Movie Bookmarks:</b>\n"]
    buttons = []
    for idx, item in enumerate(items, start=1):
        mname = item["movie_name"]
        lines.append(f"{idx}. <code>{mname}</code>")
        buttons.append([InlineKeyboardButton(f"❌ Remove: {mname[:35]}", callback_data=f"delbm:{item['norm_name'][:45]}")])

    await message.reply_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode=enums.ParseMode.HTML,
    )


@Client.on_callback_query(filters.regex(r"^delbm:"), group=-1)
async def delete_bookmark_cb(client, query):
    norm_name = query.data.split(":", 1)[1]
    removed = await remove_bookmark(query.from_user.id, norm_name)
    if removed:
        await query.answer("Bookmark removed!", show_alert=True)
        items = await get_user_bookmarks(query.from_user.id)
        if not items:
            return await query.message.edit_text("📭 <b>All bookmarks cleared.</b>", parse_mode=enums.ParseMode.HTML)
        lines = ["🔖 <b>Your Active Movie Bookmarks:</b>\n"]
        buttons = []
        for idx, item in enumerate(items, start=1):
            mname = item["movie_name"]
            lines.append(f"{idx}. <code>{mname}</code>")
            buttons.append([InlineKeyboardButton(f"❌ Remove: {mname[:35]}", callback_data=f"delbm:{item['norm_name'][:45]}")])
        await query.message.edit_text(
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode=enums.ParseMode.HTML,
        )
    else:
        await query.answer("Bookmark already removed.", show_alert=True)


async def notify_bookmarked_users(bot: Client, file_name: str, caption: str = ""):
    """Called whenever a new file is saved in DB (live channel or manual index)."""
    try:
        matches = await find_and_consume_matching_bookmarks(file_name, caption)
        for doc in matches:
            user_id = doc["user_id"]
            movie_name = doc["movie_name"]
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=(
                        f"🔔 <b>Good News! Your Bookmarked Movie is Now Available!</b>\n\n"
                        f"🎬 <b>Movie:</b> <code>{movie_name}</code>\n\n"
                        f"👉 Search <code>{movie_name}</code> here now to get it!"
                    ),
                    parse_mode=enums.ParseMode.HTML,
                )
            except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
                pass
            except Exception as exc:
                logger.debug("Bookmark notify failed for %s: %s", user_id, exc)
    except Exception as e:
        logger.error("Bookmark matching error: %s", e)
