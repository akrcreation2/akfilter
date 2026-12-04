# Kanged From @TroJanZheX
import asyncio
import re
import ast
import math
from pyrogram.errors.exceptions.bad_request_400 import MediaEmpty, PhotoInvalidDimensions, WebpageMediaEmpty
from Script import script
import pyrogram
from database.connections_mdb import active_connection, all_connections, delete_connection, if_active, make_active, \
    make_inactive
from info import ADMINS, AUTH_USERS, CUSTOM_FILE_CAPTION, AUTH_GROUPS, P_TTI_SHOW_OFF, IMDB, \
    SINGLE_BUTTON, SPELL_CHECK_REPLY, IMDB_TEMPLATE, IS_VERIFY, HOW_TO_VERIFY
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, ReplyKeyboardMarkup
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, MessageNotModified, PeerIdInvalid
from utils import get_size, is_subscribed, get_poster, search_gagala, temp, get_settings, save_group_settings, create_invite_links, get_shortlink, check_verification, get_token
from database.users_chats_db import db
from info import HYPER_MODE
from database.ia_filterdb import Media, get_file_details, get_search_results
from ai_search.integration import ai_aware_search
from ai_search.discovery import discover_movies_with_timeout, looks_like_discovery_query
from ai_search.discovery_store import get as get_discovery, put as put_discovery
import os
import aiohttp
from database.filters_mdb import (
    del_all,
    find_filter,
    get_filters,
)
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)

BUTTONS = {}
RESULT_KEYBOARDS = {}
RESULT_STATE = {}
SPELL_CHECK = {}


def _get_primary_media_text(file):
    """Return caption if present and non-empty, otherwise fall back to file_name."""
    caption = (getattr(file, "caption", None) or "").strip()
    file_name = (getattr(file, "file_name", None) or "").strip()
    if caption:
        # Take the first meaningful line of caption if multi-line promotional text exists
        lines = [line.strip() for line in caption.splitlines() if line.strip()]
        for line in lines:
            # Skip pure telegram channel links/usernames to pick actual title line
            if not re.match(r'^(@\w+|https?://\S+|t\.me/\S+|join\b)', line, re.I):
                return line
        return lines[0]
    return file_name


def _get_combined_media_text(file):
    """Combine caption and file_name so both are searched/extracted accurately."""
    caption = (getattr(file, "caption", None) or "").strip()
    file_name = (getattr(file, "file_name", None) or "").strip()
    return f"{caption} {file_name}".strip()


def _format_clean_file_label(file):
    """Build '(Size) Movie name (Year) language subtitles' preferring caption over file_name."""
    primary_text = _get_primary_media_text(file)
    combined_text = _get_combined_media_text(file)
    file_size = get_size(getattr(file, "file_size", 0) or 0)

    # Extract Year from primary text first, then combined text
    year_match = re.search(r'\b(19\d{2}|20\d{2})\b', primary_text) or re.search(r'\b(19\d{2}|20\d{2})\b', combined_text)
    year = f"({year_match.group(1)})" if year_match else ""

    # Extract Languages from combined (caption + file_name) so nothing is missed
    lang_patterns = [
        (r'\b(kannada|kannad|kanada|kann|kan|kn)\b', "Kan"),
        (r'\b(hindi|hin|hi)\b', "Hin"),
        (r'\b(telugu|tel|te)\b', "Tel"),
        (r'\b(tamil|tam|ta)\b', "Tam"),
        (r'\b(malayalam|mal|mly|ml)\b', "Mal"),
        (r'\b(english|eng|en)\b', "Eng"),
        (r'\b(bengali|bangla|ben|bn)\b', "Ben"),
        (r'\b(marathi|mar|mr)\b', "Mar"),
        (r'\b(multi|dual)\b', "Multi"),
    ]
    found_langs = [short for pat, short in lang_patterns if re.search(pat, combined_text, re.I)]
    lang_str = "/".join(dict.fromkeys(found_langs)) if found_langs else ""

    # Extract Subtitles from combined text
    sub_str = "ESub" if re.search(r'\b(esub|esubs|msub|msubs|sub|subs|subtitle|subtitles)\b', combined_text, re.I) else ""

    # Clean Title from primary text (caption first, fallback to file_name)
    clean_name = re.sub(r'\.(mkv|mp4|avi|webm|mov|flv)$', '', primary_text, flags=re.I)
    clean_name = re.sub(r'(@\w+|www\.\S+|https?://\S+)', '', clean_name)
    if year_match and year_match.group(1) in clean_name:
        clean_name = clean_name.split(year_match.group(1))[0]
    else:
        clean_name = re.split(
            r'\b(2160p|1440p|1080p|720p|540p|480p|360p|4k|uhd|hdrip|web-?dl|webrip|bluray|dvdrip|camrip|predvd)\b',
            clean_name, maxsplit=1, flags=re.I
        )[0]
    clean_name = re.sub(r'[._\[\]\(\)\-]+', ' ', clean_name)
    clean_name = re.sub(r'\s+', ' ', clean_name).strip()

    if not clean_name:
        fallback = getattr(file, "file_name", "") or primary_text
        clean_name = re.sub(r'[._]+', ' ', fallback).strip()

    parts = [f"({file_size})", clean_name, year, lang_str, sub_str]
    return " ".join(p for p in parts if p)


def _extract_popup_details(file):
    """Build exact Key Info popup text preferring caption over file_name."""
    primary_text = _get_primary_media_text(file)
    combined_text = _get_combined_media_text(file)

    clean_full_title = re.sub(r'\.(mkv|mp4|avi|webm|mov|flv)$', '', primary_text, flags=re.I)
    clean_full_title = re.sub(r'[._]+', ' ', clean_full_title).strip()

    lang_map = [
        (r'\b(kannada|kannad|kanada|kann|kan|kn)\b', "Kannada"),
        (r'\b(hindi|hin|hi)\b', "Hindi"),
        (r'\b(english|eng|en)\b', "English"),
        (r'\b(telugu|tel|te)\b', "Telugu"),
        (r'\b(tamil|tam|ta)\b', "Tamil"),
        (r'\b(malayalam|mal|mly|ml)\b', "Malayalam"),
        (r'\b(bengali|bangla|ben|bn)\b', "Bengali"),
        (r'\b(marathi|mar|mr)\b', "Marathi"),
        (r'\b(multi|dual)\b', "Multi-Audio"),
    ]
    found_langs = [full for pat, full in lang_map if re.search(pat, combined_text, re.I)]
    languages = ", ".join(dict.fromkeys(found_langs)) if found_langs else "Not Mentioned"

    qual_match = re.search(r'\b(2160p|4K|UHD|1440p|1080p|720p|540p|480p|360p)\b', combined_text, re.I)
    quality = qual_match.group(1) if qual_match else "Not Mentioned"
    if quality.lower() in ["4k", "uhd"]:
        quality = quality.upper()

    if re.search(r'\b(esub|esubs)\b', combined_text, re.I):
        subtitles = "ESub"
    elif re.search(r'\b(msub|msubs)\b', combined_text, re.I):
        subtitles = "MSub"
    elif re.search(r'\b(sub|subs|subtitle|subtitles)\b', combined_text, re.I):
        subtitles = "Available"
    else:
        subtitles = "No Subtitles"

    return (
        f"{clean_full_title}\n\n"
        f"Language:- {languages}\n"
        f"Quality:- {quality}\n"
        f"Subtitles:- {subtitles}"
    )


def _build_file_button_row(file, callback_prefix="files", key_mode=False):
    """Build full-width file button; routes to popup if key_mode=True else normal download."""
    label = _format_clean_file_label(file)
    if key_mode:
        return [InlineKeyboardButton(text=f"🔑 {label}", callback_data=f"fileinfo#{file.file_id}")]
    return [InlineKeyboardButton(text=label, callback_data=f"{callback_prefix}#{file.file_id}")]


def _key_toggle_row(control_key, key_mode=False):
    """Build the top Key Info mode toggle button row."""
    text = "🔑 Key Info: ON (Tap file for details)" if key_mode else "🔑 Key Info: OFF"
    return [InlineKeyboardButton(text, callback_data=f"resultkeymode:{control_key}")]


async def _show_ai_discovery(client, message, query_text):
    """Show AI-discovered movie titles as buttons; do not query Media here."""
    movies = await discover_movies_with_timeout(query_text)
    if not movies:
        return False

    owner_id = message.from_user.id if message.from_user else 0
    token = put_discovery(owner_id, movies)
    page_size = 10
    page = movies[:page_size]
    buttons = []
    for index, movie in enumerate(page):
        label = movie.title
        if movie.year:
            label = f"{label} ({movie.year})"
        buttons.append([InlineKeyboardButton(label[:60], callback_data=f"aidisc:{token}:{index}")])

    if len(movies) > page_size:
        buttons.append([
            InlineKeyboardButton("NEXT ▶️", callback_data=f"aidiscpage:{token}:10")
        ])

    text = "🎬 <b>AI Movie Discovery</b>\n\n"
    text += "I found these movie titles from public movie information.\n"
    text += "Select a movie to search your bot's available files."
    try:
        await message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode=enums.ParseMode.HTML,
            quote=True,
        )
    except Exception:
        return False
    return True


async def _show_ai_discovery_page(query, token, offset):
    movies = get_discovery(token, query.from_user.id)
    if movies is None:
        await query.answer("This AI search has expired. Search again.", show_alert=True)
        return
    page_size = 10
    page = movies[offset:offset + page_size]
    if not page:
        await query.answer("No more movies.", show_alert=True)
        return
    buttons = []
    for index, movie in enumerate(page, start=offset):
        label = movie.title
        if movie.year:
            label = f"{label} ({movie.year})"
        buttons.append([InlineKeyboardButton(label[:60], callback_data=f"aidisc:{token}:{index}")])
    nav = []
    if offset > 0:
        nav.append(InlineKeyboardButton("◀️ BACK", callback_data=f"aidiscpage:{token}:{max(0, offset-page_size)}"))
    if offset + page_size < len(movies):
        nav.append(InlineKeyboardButton("NEXT ▶️", callback_data=f"aidiscpage:{token}:{offset+page_size}"))
    if nav:
        buttons.append(nav)
    try:
        await query.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(buttons))
    except MessageNotModified:
        pass
    await query.answer()


@Client.on_message(filters.group | filters.private & filters.text & filters.incoming) 
async def give_filter(client, message):
    
    k = await manual_filters(client, message)
    if k == False:
        await auto_filter(client, message)
        
@Client.on_callback_query(filters.regex(r"^next"))
async def next_page(bot, query):
    ident, req, key, offset = query.data.split("_")
    if int(req) not in [query.from_user.id, 0]:
        return await query.answer("**Search for Yourself**🔎", show_alert=True)

    try:
        offset = int(offset)
    except:
        offset = 0

    search = BUTTONS.get(key)
    if not search:
        await query.answer(script.OLD_MES, show_alert=True)
        return

    state = RESULT_STATE.get(key, {})
    key_mode = bool(state.get("key_mode", False))
    filtered_files = state.get("filtered_files")
    if filtered_files is not None:
        total = len(filtered_files)
        files = filtered_files[offset:offset + 10]
        if not files:
            return await query.answer("No more files on this page.", show_alert=True)
        state.update({"current_files": files, "offset": offset, "total": total})
        RESULT_STATE[key] = state
        keyboard = _build_filter_keyboard(key, int(req), filtered_files, offset)
        RESULT_KEYBOARDS[key] = list(keyboard)
        try:
            await query.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(keyboard))
        except MessageNotModified:
            pass
        await query.answer()
        return
    else:
        files, n_offset, total = await ai_aware_search(search, offset=offset, filter=True)
        try:
            n_offset = int(n_offset)
        except Exception:
            n_offset = 0
    if not files:
        return await query.answer("No more files on this page.", show_alert=True)
    state.update({"current_files": files, "offset": offset, "total": total})
    RESULT_STATE[key] = state

    if HYPER_MODE:
        cap_lines = []
        for file in files:
            file_link = f"https://t.me/{temp.U_NAME}?start=file_{file.file_id}"
            cap_lines.append(f"📁 {get_size(file.file_size)} - [{_get_primary_media_text(file)}]({file_link})")
        cap_text = "\n".join(cap_lines)
        btn = []
    else:
        btn = [_build_file_button_row(file, "files", key_mode=key_mode) for file in files]
            
    if 0 < offset <= 10:
        off_set = 0
    elif offset == 0:
        off_set = None
    else:
        off_set = offset - 10

    if n_offset == 0:
        btn.append(
            [
                InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages")
            ]
        )
    elif off_set is None:
        btn.append(
            [
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
            ]
        )
    else:
        btn.append(
            [
                InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
            ]
        )
    btn.insert(0, _key_toggle_row(key, key_mode=key_mode))
    btn.insert(0, [
        InlineKeyboardButton("📤 SEND ALL", callback_data=f"resultall:{key}"),
        InlineKeyboardButton("🌐 LANGUAGES", callback_data=f"resultlang:{key}"),
        InlineKeyboardButton("🎞 QUALITY", callback_data=f"resultquality:{key}"),
    ])
    RESULT_KEYBOARDS[key] = list(btn)
    state.update({
        "current_files": files,
        "offset": offset,
        "total": total,
        "n_offset": n_offset,
        "req": int(req),
        "prefix": "files",
    })
    RESULT_STATE[key] = state

    try:
        if HYPER_MODE:
            await query.edit_message_text(
                text=cap_text,
                reply_markup=InlineKeyboardMarkup(btn),
                parse_mode=enums.ParseMode.MARKDOWN,
                disable_web_page_preview=True
            )
        else:
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup(btn)
            )
    except MessageNotModified:
        pass

    await query.answer()

@Client.on_callback_query(filters.regex(r"^spol")) 
async def advantage_spoll_choker(bot, query):
    _, user, movie_ = query.data.split('#')
    if int(user) != 0 and query.from_user.id != int(user):
        return await query.answer("Search for Yourself🔎", show_alert=True)
    if movie_ == "close_spellcheck":
        return await query.message.delete()
    movies = SPELL_CHECK.get(query.message.reply_to_message.id)
    if not movies:
        return await query.answer(script.OLD_MES, show_alert=True)
    movie = movies[(int(movie_))]
    await query.answer(script.CHK_MOV_ALRT)
    k = await manual_filters(bot, query.message, text=movie)
    if k == False:
        files, offset, total_results = await ai_aware_search(movie, offset=0, filter=True)
        if files:
            k = (movie, files, offset, total_results)
            await auto_filter(bot, query, k)
        else:
            k = await query.message.edit(script.MOV_NT_FND)
            await asyncio.sleep(10)
            await k.delete()


@Client.on_callback_query()
async def cb_handler(client: Client, query: CallbackQuery):
    if query.data.startswith("fileinfo#"):
        file_id = query.data.split("#", 1)[1]
        details = await get_file_details(file_id)
        if not details:
            return await query.answer("File details not found!", show_alert=True)
        media = details[0]
        popup_text = _extract_popup_details(media)
        return await query.answer(popup_text[:200], show_alert=True)

    if query.data.startswith("resultkeymode:"):
        key = query.data.split(":", 1)[1]
        state = RESULT_STATE.get(key)
        if not state or key not in BUTTONS:
            return await query.answer("Search expired. Please search again.", show_alert=True)
        new_mode = not bool(state.get("key_mode", False))
        state["key_mode"] = new_mode
        RESULT_STATE[key] = state

        filtered_files = state.get("filtered_files")
        offset = state.get("offset", 0)
        req = state.get("req", query.from_user.id)
        if filtered_files is not None:
            keyboard = _build_filter_keyboard(key, req, filtered_files, offset)
        else:
            current_files = state.get("current_files") or []
            total = state.get("total", len(current_files))
            n_offset = state.get("n_offset", 0)
            prefix = state.get("prefix", "files")
            keyboard = [_build_file_button_row(f, prefix, key_mode=new_mode) for f in current_files]
            if total > 10:
                off_set = 0 if 0 < offset <= 10 else (None if offset == 0 else offset - 10)
                if not n_offset:
                    keyboard.append([
                        InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                        InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages")
                    ])
                elif off_set is None:
                    keyboard.append([
                        InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                        InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
                    ])
                else:
                    keyboard.append([
                        InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                        InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                        InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
                    ])
            else:
                keyboard.append([InlineKeyboardButton(text="📃 1/1", callback_data="pages")])
            keyboard.insert(0, _key_toggle_row(key, key_mode=new_mode))
            keyboard.insert(0, [
                InlineKeyboardButton("📤 SEND ALL", callback_data=f"resultall:{key}"),
                InlineKeyboardButton("🌐 LANGUAGES", callback_data=f"resultlang:{key}"),
                InlineKeyboardButton("🎞 QUALITY", callback_data=f"resultquality:{key}"),
            ])

        RESULT_KEYBOARDS[key] = list(keyboard)
        try:
            await query.message.edit_reply_markup(InlineKeyboardMarkup(keyboard))
        except MessageNotModified:
            pass
        return await query.answer("🔑 Key Info ON: Tap any file to view details" if new_mode else "🔑 Key Info OFF: Tap any file to download")

    if query.data.startswith("streamlinks#"):
        file_id = query.data.split("#", 1)[1]
        try:
            details = await get_file_details(file_id)
            if not details:
                return await query.answer("File is no longer available.", show_alert=True)
            media = details[0]
            server_url = (
                os.environ.get("DOWNLOAD_SERVER_URL")
                or os.environ.get("STREAM_URL")
                or os.environ.get("KEEP_ALIVE_URL")
                or ""
            ).rstrip("/")
            api_key = (
                os.environ.get("DOWNLOAD_SERVER_API_KEY")
                or os.environ.get("STREAM_SECRET")
                or os.environ.get("API_SECRET")
                or ""
            )
            if not server_url or not api_key:
                missing = []
                if not server_url:
                    missing.append("STREAM_URL")
                if not api_key:
                    missing.append("STREAM_SECRET (same value as Render API_SECRET)")
                return await query.answer(
                    "Download server configuration missing: " + ", ".join(missing),
                    show_alert=True
                )
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
                async with session.post(
                    f"{server_url}/api/links",
                    json={"file_id": file_id, "file_name": getattr(media, "file_name", "file")},
                    headers={"Authorization": f"Bearer {api_key}"},
                ) as response:
                    payload = await response.json(content_type=None)
                    if response.status != 200:
                        raise RuntimeError(payload.get("error", "Download server request failed"))
            watch_url = payload["stream_url"]
            download_url = payload["download_url"]
            expires_at = int(payload["expires_at"])
            from datetime import datetime, timezone
            expiry_text = datetime.fromtimestamp(expires_at, timezone.utc).strftime("%d %b %Y, %H:%M UTC")
            message_text = (
                f"🎬 <b>{getattr(media, 'file_name', 'Your file')}</b>\n\n"
                f"<b>Stream online:</b> {watch_url}\n\n"
                f"<b>Download link:</b> {download_url}\n\n"
                f"⏳ <b>Links will be active for only 24 hours.</b>\n"
                f"<i>Expires: {expiry_text}</i>"
            )
            await query.message.reply_text(message_text, disable_web_page_preview=True)
            return await query.answer("24-hour stream/download links created.")
        except Exception as exc:
            logger.exception("Could not create stream/download links: %s", exc)
            return await query.answer("Could not create links. Check STREAM_URL and LOG_CHANNEL settings.", show_alert=True)

    # Route result-control callbacks here before catch-all
    if query.data.startswith("resultlang:"):
        return await result_language_menu(client, query)
    elif query.data.startswith("resultquality:"):
        return await result_quality_menu(client, query)
    elif query.data.startswith("resultapply:"):
        return await result_apply_filter(client, query)
    elif query.data.startswith("resultback:"):
        return await result_back(client, query)
    elif query.data.startswith("resultall:"):
        return await result_send_all(client, query)
    elif query.data.startswith("resultundo:"):
        return await result_undo_filter(client, query)
    elif query.data.startswith("resultreset:"):
        return await result_reset_filters(client, query)
    elif query.data.startswith("aidiscpage:"):
        _, token, offset = query.data.split(":", 2)
        try:
            offset = int(offset)
        except Exception:
            offset = 0
        return await _show_ai_discovery_page(query, token, offset)
    elif query.data.startswith("aidisc:"):
        _, token, index = query.data.split(":", 2)
        try:
            index = int(index)
        except Exception:
            return await query.answer("Invalid movie selection.", show_alert=True)
        movies = get_discovery(token, query.from_user.id)
        if movies is None or index < 0 or index >= len(movies):
            return await query.answer("This AI search has expired. Search again.", show_alert=True)
        movie = movies[index]
        await query.answer()

        async def _search_all_variants():
            clean_title = re.sub(r"[^\w\s]", " ", movie.title)
            clean_title = re.sub(r"\s+", " ", clean_title).strip()
            compact_title = re.sub(r"[.:'\"-]+", "", movie.title)
            compact_title = re.sub(r"\s+", " ", compact_title).strip()

            search_variants = []
            if movie.year:
                search_variants.append(f"{movie.title} {movie.year}")
                search_variants.append(f"{compact_title} {movie.year}")
            search_variants.extend([movie.title, compact_title, clean_title])

            found_files, found_offset, found_total, used_variant = [], "", 0, (compact_title or movie.title)
            for variant in dict.fromkeys(v for v in search_variants if v):
                found_files, found_offset, found_total = await get_search_results(variant, None, 10, 0, True)
                if found_files:
                    used_variant = variant
                    break
            if not found_files and compact_title:
                found_files, found_offset, found_total = await ai_aware_search(compact_title, None, 10, 0, True)
                if found_files:
                    used_variant = compact_title
            return found_files, found_offset, found_total, used_variant

        search_task = asyncio.create_task(_search_all_variants())
        frames = ["🔎", "🔍", "🔎", "🔍"]
        step = 0
        while not search_task.done():
            icon = frames[step % len(frames)]
            try:
                await query.message.edit_text(
                    f"{icon} <b>Please wait, I am searching my database...</b>\n\n🎬 <i>{movie.title}</i>",
                    parse_mode=enums.ParseMode.HTML,
                )
            except Exception:
                pass
            step += 1
            await asyncio.sleep(0.7)

        files, offset, total, used_variant = await search_task
        if not files:
            return await query.message.edit_text(
                f"❌ <b>{movie.title}</b>" + (f" ({movie.year})" if movie.year else "") +
                "\n\nNo matching files are available in this bot.",
                parse_mode=enums.ParseMode.HTML,
            )

        key = f"{query.message.chat.id}-{query.message.id}"
        BUTTONS[key] = used_variant

        buttons = [
            [
                InlineKeyboardButton("📤 SEND ALL", callback_data=f"resultall:{key}"),
                InlineKeyboardButton("🌐 LANGUAGES", callback_data=f"resultlang:{key}"),
                InlineKeyboardButton("🎞 QUALITY", callback_data=f"resultquality:{key}"),
            ],
            _key_toggle_row(key, key_mode=False),
        ]
        for f in files:
            buttons.append(_build_file_button_row(f, "files", key_mode=False))
        RESULT_KEYBOARDS[key] = list(buttons)
        RESULT_STATE[key] = {
            "search": used_variant,
            "filtered_files": None,
            "current_files": list(files),
            "offset": 0,
            "total": total,
            "n_offset": int(offset) if str(offset).isdigit() else 0,
            "req": query.from_user.id,
            "prefix": "files",
            "key_mode": False,
            "filter_kind": None,
            "filter_value": None,
        }
        await query.message.edit_text(
            f"🎬 <b>{movie.title}</b>" + (f" ({movie.year})" if movie.year else "") +
            "\n\n📁 Available files:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode=enums.ParseMode.HTML,
        )
        return
    elif query.data == "close_data":
        await query.message.delete()
    elif query.data == "delallconfirm":
        userid = query.from_user.id
        chat_type = query.message.chat.type

        if chat_type == enums.ChatType.PRIVATE:
            grpid = await active_connection(str(userid))
            if grpid is not None:
                grp_id = grpid
                try:
                    chat = await client.get_chat(grpid)
                    title = chat.title
                except:
                    await query.message.edit_text("Make sure I'm present in your group!!", quote=True)
                    return await query.answer('Piracy Is Crime')
            else:
                await query.message.edit_text(
                    "I'm not connected to any groups!\nCheck /connections or connect to any groups",
                    quote=True
                )
                return await query.answer('THIS IS A OPEN SOURCE PROJECT SEARCH IS IMPOSSIBLE ')

        elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
            grp_id = query.message.chat.id
            title = query.message.chat.title

        else:
            return await query.answer('Piracy Is Crime')

        st = await client.get_chat_member(grp_id, userid)
        if (st.status == enums.ChatMemberStatus.OWNER) or (str(userid) in ADMINS):
            await del_all(query.message, grp_id, title)
        else:
            await query.answer("You need to be Group Owner or an Auth User to do that!", show_alert=True)
    elif query.data == "delallcancel":
        userid = query.from_user.id
        chat_type = query.message.chat.type

        if chat_type == enums.ChatType.PRIVATE:
            await query.message.reply_to_message.delete()
            await query.message.delete()

        elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
            grp_id = query.message.chat.id
            st = await client.get_chat_member(grp_id, userid)
            if (st.status == enums.ChatMemberStatus.OWNER) or (str(userid) in ADMINS):
                await query.message.delete()
                try:
                    await query.message.reply_to_message.delete()
                except:
                    pass
            else:
                await query.answer("That's not for you!!", show_alert=True)
    elif "groupcb" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        act = query.data.split(":")[2]
        hr = await client.get_chat(int(group_id))
        title = hr.title
        user_id = query.from_user.id

        if act == "":
            stat = "CONNECT"
            cb = "connectcb"
        else:
            stat = "DISCONNECT"
            cb = "disconnect"

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"{stat}", callback_data=f"{cb}:{group_id}"),
             InlineKeyboardButton("DELETE", callback_data=f"deletecb:{group_id}")],
            [InlineKeyboardButton("BACK", callback_data="backcb")]
        ])

        await query.message.edit_text(
            f"Group Name : **{title}**\nGroup ID : `{group_id}`",
            reply_markup=keyboard,
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return await query.answer('Piracy Is Crime')
    elif "connectcb" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        hr = await client.get_chat(int(group_id))

        title = hr.title

        user_id = query.from_user.id

        mkact = await make_active(str(user_id), str(group_id))

        if mkact:
            await query.message.edit_text(
                f"Connected to **{title}**",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        else:
            await query.message.edit_text('Some error occurred!!', parse_mode=enums.ParseMode.MARKDOWN)
        return await query.answer('Piracy Is Crime')
    elif "disconnect" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        hr = await client.get_chat(int(group_id))

        title = hr.title
        user_id = query.from_user.id

        mkinact = await make_inactive(str(user_id))

        if mkinact:
            await query.message.edit_text(
                f"Disconnected from **{title}**",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        else:
            await query.message.edit_text(
                f"Some error occurred!!",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        return await query.answer('Piracy Is Crime')
    elif "deletecb" in query.data:
        await query.answer()

        user_id = query.from_user.id
        group_id = query.data.split(":")[1]

        delcon = await delete_connection(str(user_id), str(group_id))

        if delcon:
            await query.message.edit_text(
                "Successfully deleted connection"
            )
        else:
            await query.message.edit_text(
                f"Some error occurred!!",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        return await query.answer('Piracy Is Crime')
    elif query.data == "backcb":
        await query.answer()

        userid = query.from_user.id

        groupids = await all_connections(str(userid))
        if groupids is None:
            await query.message.edit_text(
                "There are no active connections!! Connect to some groups first.",
            )
            return await query.answer('Piracy Is Crime')
        buttons = []
        for groupid in groupids:
            try:
                ttl = await client.get_chat(int(groupid))
                title = ttl.title
                active = await if_active(str(userid), str(groupid))
                act = " - ACTIVE" if active else ""
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text=f"{title}{act}", callback_data=f"groupcb:{groupid}:{act}"
                        )
                    ]
                )
            except:
                pass
        if buttons:
            await query.message.edit_text(
                "Your connected group details ;\n\n",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
    elif "alertmessage" in query.data:
        grp_id = query.message.chat.id
        i = query.data.split(":")[1]
        keyword = query.data.split(":")[2]
        reply_text, btn, alerts, fileid = await find_filter(grp_id, keyword)
        if alerts is not None:
            alerts = ast.literal_eval(alerts)
            alert = alerts[int(i)]
            alert = alert.replace("\\n", "\n").replace("\\t", "\t")
            await query.answer(alert, show_alert=True)
    if query.data.startswith("file"):
        ident, file_id = query.data.split("#")
        files_ = await get_file_details(file_id)
        if not files_:
            return await query.answer('No such file exist.')
        files = files_[0]
        title = files.file_name
        size = get_size(files.file_size)
        f_caption = files.caption
        settings = await get_settings(query.message.chat.id)
        if CUSTOM_FILE_CAPTION:
            try:
                f_caption = CUSTOM_FILE_CAPTION.format(file_name='' if title is None else title,
                                                       file_size='' if size is None else size,
                                                       file_caption='' if f_caption is None else f_caption)
            except Exception as e:
                logger.exception(e)
            f_caption = f_caption
        if f_caption is None:
            f_caption = f"{files.file_name}"

        try:
            if not await is_subscribed(query.from_user.id, client):
                invite_links = await create_invite_links(client)
                first_link = next(iter(invite_links.values()), f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
                await query.answer(url=first_link)
                return
            elif settings['botpm']:
                await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
                return
            else:
                if clicked == typed:
                    if IS_VERIFY and not await check_verification(client, query.from_user.id):
                        btn = [[
                            InlineKeyboardButton("Vᴇʀɪғʏ", url=await get_token(client, query.from_user.id, f"https://telegram.me/{temp.U_NAME}?start=", file_id)),
                            InlineKeyboardButton("Hᴏᴡ Tᴏ Vᴇʀɪғʏ", url=HOW_TO_VERIFY)
                        ]]
                        await client.send_message(
                            chat_id=query.from_user.id,
                            text="<b>Yᴏᴜ ᴀʀᴇ ɴᴏᴛ ᴠᴇʀɪғɪᴇᴅ!\nKɪɴᴅʟʏ ᴠᴇʀɪғʏ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ Sᴏ ᴛʜᴀᴛ ʏᴏᴜ ᴄᴀɴ ɢᴇᴛ ᴀᴄᴄᴇss ᴛᴏ ᴜɴʟɪᴍɪᴛᴇᴅ ᴍᴏᴠɪᴇs ᴜɴᴛɪʟ 24 ʜᴏᴜʀs ғʀᴏᴍ ɴᴏᴡ !</b>",
                            protect_content=True if ident == 'checksubp' else False,
                            disable_web_page_preview=True,
                            parse_mode=enums.ParseMode.HTML,
                            reply_markup=InlineKeyboardMarkup(btn)
                        )
                        return await query.answer("Hᴇʏ, Yᴏᴜ ʜᴀᴠᴇ ɴᴏᴛ ᴠᴇʀɪғɪᴇᴅ ᴛᴏᴅᴀʏ. Yᴏᴜ ʜᴀᴠᴇ ᴛᴏ ᴠᴇʀɪғʏ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ. Cʜᴇᴄᴋ ᴍʏ PM ᴛᴏ ᴠᴇʀɪғʏ ᴀɴᴅ ɢᴇᴛ ғɪʟᴇs !", show_alert=True)
                    else:
                        await client.send_cached_media(
                            chat_id=query.from_user.id,
                            file_id=file_id,
                            caption=f_caption,
                            protect_content=True if ident == "filep" else False,
                            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Generate Stream / Download", callback_data=f"streamlinks#{file_id}")]])
                        )
        except UserIsBlocked:
            await query.answer('Unblock the bot mahn !', show_alert=True)
        except PeerIdInvalid:
            await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
        except Exception as e:
            await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
    elif query.data.startswith("checksub"):
        if not await is_subscribed(query.from_user.id, client):
            await query.answer("I Like Your Smartness, But Don't Be Oversmart", show_alert=True)
            return
        ident, file_id = query.data.split("#")
        files_ = await get_file_details(file_id)
        if not files_:
            return await query.answer('No such file exist.')
        files = files_[0]
        title = files.file_name
        size = get_size(files.file_size)
        f_caption = files.caption
        if CUSTOM_FILE_CAPTION:
            try:
                f_caption = CUSTOM_FILE_CAPTION.format(file_name='' if title is None else title,
                                                       file_size='' if size is None else size,
                                                       file_caption='' if f_caption is None else f_caption)
            except Exception as e:
                logger.exception(e)
                f_caption = f_caption
        if f_caption is None:
            f_caption = f"{title}"
        await query.answer()
        if IS_VERIFY and not await check_verification(client, query.from_user.id):
            btn = [[
                InlineKeyboardButton("Vᴇʀɪғʏ", url=await get_token(client, query.from_user.id, f"https://telegram.me/{temp.U_NAME}?start=", file_id)),
                InlineKeyboardButton("Hᴏᴡ Tᴏ Vᴇʀɪғʏ", url=HOW_TO_VERIFY)
            ]]
            await client.send_message(
                chat_id=query.from_user.id,
                text="<b>Yᴏᴜ ᴀʀᴇ ɴᴏᴛ ᴠᴇʀɪғɪᴇᴅ!\nKɪɴᴅʟʏ ᴠᴇʀɪғʏ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ Sᴏ ᴛʜᴀᴛ ʏᴏᴜ ᴄᴀɴ ɢᴇᴛ ᴀᴄᴄᴇss ᴛᴏ ᴜɴʟɪᴍɪᴛᴇᴅ ᴍᴏᴠɪᴇs ᴜɴᴛɪʟ 24 ʜᴏᴜʀs ғʀᴏᴍ ɴᴏᴡ !</b>",
                protect_content=True if ident == 'checksubp' else False,
                disable_web_page_preview=True,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(btn)
            )
            return
        await client.send_cached_media(
            chat_id=query.from_user.id,
            file_id=file_id,
            caption=f_caption,
            protect_content=True if ident == 'checksubp' else False,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Generate Stream / Download", callback_data=f"streamlinks#{file_id}")]])
        )
    elif query.data == "pages":
        await query.answer()
#ALERT FN IN SPELL CHECK FOR LANGAUGES TO KNOW HOW TO TYPE MOVIES esp english spell check goto adv spell check to check donot change the codes      
    elif query.data == "ksp":
        await query.answer(text=script.KAN_SPELL, show_alert="true")
    elif query.data == "esp":
        await query.answer(text=script.ENG_SPELL, show_alert="true")
    elif query.data == "msp":
        await query.answer(text=script.MAL_SPELL, show_alert="true")
    elif query.data == "hsp":
        await query.answer(text=script.HIN_SPELL, show_alert="true")
    elif query.data == "tsp":
        await query.answer(text=script.TAM_SPELL, show_alert="true")
        
    elif query.data == "start":
        buttons = [[
            InlineKeyboardButton("⚆ ʜᴏᴡ ᴛᴏ ᴜꜱᴇ ᴛʜᴇ ʙᴏᴛ ⚆", callback_data="henge")
            ],[
            InlineKeyboardButton("֎ ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘ ֎", url=f"http://t.me/{temp.U_NAME}?startgroup=true")
            ],[
            InlineKeyboardButton("♛ ᴊᴏɪɴ ᴏᴜʀ ᴍᴀɪɴ ᴄʜᴀɴɴᴇʟ ♛", url="https://t.me/+pZsXBpmZGrczNGM1")
            ],[
            InlineKeyboardButton("𖤓 ʜᴇʟᴘ 𖤓", callback_data="help"),
            InlineKeyboardButton("☠ ᴀʙᴏᴜᴛ ☠", callback_data="about")
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.START_TXT.format(query.from_user.mention, temp.U_NAME, temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
        await query.answer('Piracy Is Crime')
    elif query.data == "help":
        buttons = [[
            InlineKeyboardButton('Mᴀɴᴜᴀʟ Fɪʟᴛᴇʀ', callback_data='manuelfilter'),
            InlineKeyboardButton('Aᴜᴛᴏ Fɪʟᴛᴇʀ', callback_data='autofilter')
        ], [
            InlineKeyboardButton('Cᴏɴɴᴇᴄᴛɪᴏɴ', callback_data='coct'),
            InlineKeyboardButton('Exᴛʀᴀ Tʜɪɴɢs', callback_data='extra')
        ], [
            InlineKeyboardButton('Hᴏᴍᴇ', callback_data='start'),
            InlineKeyboardButton('Bᴀᴄᴋ', callback_data='start')
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.HELP_TXT.format(query.from_user.mention),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "henge":
        buttons = [[
            InlineKeyboardButton('ᴛᴜᴛᴏʀɪᴀʟ ᴠɪᴅᴇᴏ', url='https://t.me/open_link_trick/20')
        ],[
            InlineKeyboardButton('♛ ᴊᴏɪɴ ᴏᴜʀ ᴍᴀɪɴ ʀᴇQᴜᴇꜱᴛ ɢʀᴏᴜᴘ ♛', url='https://t.me/movie_request_group_knmlpro2')
        ],[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='start')
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.HENGE_TXT.format(temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "about":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='start'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://t.me/Knmlpro2')
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.ABOUT_TXT.format(temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "source":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='about'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://t.me/Knmlpro2')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.SOURCE_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "manuelfilter":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʙᴜᴛᴛᴏɴ', callback_data='button')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.MANUELFILTER_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "button":
        buttons = [[
           InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.BUTTON_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "autofilter":
        buttons = [[
           InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.AUTOFILTER_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "coct":
        buttons = [[
             InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.CONNECTION_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "extra":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ᴀᴅᴍɪɴ', callback_data='admin')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.EXTRAMOD_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "admin":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.ADMIN_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "stats":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('♻️', callback_data='rfrsh')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        total = await Media.count_documents()
        users = await db.total_users_count()
        chats = await db.total_chat_count()
        monsize = await db.get_db_size()
        free = 536870912 - monsize
        monsize = get_size(monsize)
        free = get_size(free)
        await query.message.edit_text(
            text=script.STATUS_TXT.format(total, users, chats, monsize, free),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "rfrsh":
        await query.answer("Fetching MongoDb DataBase")
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('♻️', callback_data='rfrsh')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        total = await Media.count_documents()
        users = await db.total_users_count()
        chats = await db.total_chat_count()
        monsize = await db.get_db_size()
        free = 536870912 - monsize
        monsize = get_size(monsize)
        free = get_size(free)
        await query.message.edit_text(
            text=script.STATUS_TXT.format(total, users, chats, monsize, free),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data.startswith("setgs"):
        ident, set_type, status, grp_id = query.data.split("#")
        grpid = await active_connection(str(query.from_user.id))

        if str(grp_id) != str(grpid):
            await query.message.edit("Your Active Connection Has Been Changed. Go To /settings.")
            return await query.answer('Piracy Is Crime')

        if status == "True":
            await save_group_settings(grpid, set_type, False)
        else:
            await save_group_settings(grpid, set_type, True)

        settings = await get_settings(grpid)

        if settings is not None:
            buttons = [
                [
                    InlineKeyboardButton('Filter Button',
                                         callback_data=f'setgs#button#{settings["button"]}#{str(grp_id)}'),
                    InlineKeyboardButton('Single' if settings["button"] else 'Double',
                                         callback_data=f'setgs#button#{settings["button"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Bot PM', callback_data=f'setgs#botpm#{settings["botpm"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["botpm"] else '❌ No',
                                         callback_data=f'setgs#botpm#{settings["botpm"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('File Secure',
                                         callback_data=f'setgs#file_secure#{settings["file_secure"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["file_secure"] else '❌ No',
                                         callback_data=f'setgs#file_secure#{settings["file_secure"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('IMDB', callback_data=f'setgs#imdb#{settings["imdb"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["imdb"] else '❌ No',
                                         callback_data=f'setgs#imdb#{settings["imdb"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Spell Check',
                                         callback_data=f'setgs#spell_check#{settings["spell_check"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["spell_check"] else '❌ No',
                                         callback_data=f'setgs#spell_check#{settings["spell_check"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Welcome', callback_data=f'setgs#welcome#{settings["welcome"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["welcome"] else '❌ No',
                                         callback_data=f'setgs#welcome#{settings["welcome"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('SʜᴏʀᴛLɪɴᴋ',
                                         callback_data=f'setgs#is_shortlink#{settings["is_shortlink"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✔ Oɴ' if settings["is_shortlink"] else '✘ Oғғ',
                                         callback_data=f'setgs#is_shortlink#{settings["is_shortlink"]}#{str(grp_id)}')
                ]
            ]
            reply_markup = InlineKeyboardMarkup(buttons)
            await query.message.edit_reply_markup(reply_markup)
    await query.answer('Piracy Is Crime')


async def auto_filter(client, msg, spoll=False):
    if not spoll:
        message = msg
        settings = await get_settings(message.chat.id)
        if message.text.startswith("/"): return  # ignore commands
        if re.findall(r"((^\/|^,|^!|^\.|^[\U0001F600-\U000E007F]).*)", message.text):
            return
        if 2 < len(message.text) <= 4000:
            search = message.text.strip()
            if looks_like_discovery_query(search):
                shown = await _show_ai_discovery(client, message, search)
                if shown:
                    return
            files, offset, total_results = await ai_aware_search(search.lower(), offset=0, filter=True)
            if not files:
                if settings["spell_check"]:
                    return await advantage_spell_chok(client, msg)
                else:
                    return
        else:
            return
    else:
        settings = await get_settings(msg.message.chat.id)
        message = msg.message.reply_to_message  # msg is CallbackQuery
        search, files, offset, total_results = spoll

    pre = 'filep' if settings['file_secure'] else 'file'
    req = message.from_user.id if message.from_user else 0
    n_offset = int(offset) if str(offset).isdigit() else 0

    if HYPER_MODE:
        cap_lines = []
        for file in files:
            file_link = f"https://t.me/{temp.U_NAME}?start={pre}_{file.file_id}"
            cap_lines.append(f"✨{get_size(file.file_size)}➵[{_get_primary_media_text(file)}]({file_link})")
        cap_text = "\n".join(cap_lines)

        btn = []
        if offset != "":
            key = f"{message.chat.id}-{message.id}"
            BUTTONS[key] = search
            btn.append([
                InlineKeyboardButton(text=f"📃 1/{math.ceil(int(total_results) / 10)}", callback_data="pages"),
                InlineKeyboardButton(text="NEXT ▶️", callback_data=f"next_{req}_{key}_{offset}")
            ])
        else:
            btn.append([InlineKeyboardButton(text="📃 1/1", callback_data="pages")])
    else:
        btn = [_build_file_button_row(file, pre, key_mode=False) for file in files]
        if offset != "":
            key = f"{message.chat.id}-{message.id}"
            BUTTONS[key] = search
            btn.append([
                InlineKeyboardButton(text=f"📃 1/{math.ceil(int(total_results) / 10)}", callback_data="pages"),
                InlineKeyboardButton(text="NEXT ▶️", callback_data=f"next_{req}_{key}_{offset}")
            ])
        else:
            btn.append([InlineKeyboardButton(text="📃 1/1", callback_data="pages")])
            
    control_key = f"{message.chat.id}-{message.id}"
    BUTTONS[control_key] = search
    btn.insert(0, _key_toggle_row(control_key, key_mode=False))
    btn.insert(0, [
        InlineKeyboardButton("📤 SEND ALL", callback_data=f"resultall:{control_key}"),
        InlineKeyboardButton("🌐 LANGUAGES", callback_data=f"resultlang:{control_key}"),
        InlineKeyboardButton("🎞 QUALITY", callback_data=f"resultquality:{control_key}"),
    ])
    RESULT_KEYBOARDS[control_key] = list(btn)
    RESULT_STATE[control_key] = {
        "search": search,
        "filtered_files": None,
        "current_files": list(files),
        "offset": 0,
        "total": total_results,
        "n_offset": n_offset,
        "req": req,
        "prefix": pre,
        "key_mode": False,
        "filter_kind": None,
        "filter_value": None,
    }

    imdb = await get_poster(search, file=_get_primary_media_text(files[0])) if settings["imdb"] else None
    TEMPLATE = settings['template']
    if imdb:
        cap = TEMPLATE.format(
            query=search,
            title=imdb['title'],
            votes=imdb['votes'],
            aka=imdb["aka"],
            seasons=imdb["seasons"],
            box_office=imdb['box_office'],
            localized_title=imdb['localized_title'],
            kind=imdb['kind'],
            imdb_id=imdb["imdb_id"],
            cast=imdb["cast"],
            runtime=imdb["runtime"],
            countries=imdb["countries"],
            certificates=imdb["certificates"],
            languages=imdb["languages"],
            director=imdb["director"],
            writer=imdb["writer"],
            producer=imdb["producer"],
            composer=imdb["composer"],
            cinematographer=imdb["cinematographer"],
            music_team=imdb["music_team"],
            distributors=imdb["distributors"],
            release_date=imdb['release_date'],
            year=imdb['year'],
            genres=imdb['genres'],
            poster=imdb['poster'],
            plot=imdb['plot'],
            rating=imdb['rating'],
            url=imdb['url'],
            **locals()
        )
    else:
        cap = script.RESULT_TXT.format(search)

    if imdb and imdb.get('poster'):
        try:
            delauto = await message.reply_photo(
                photo=imdb.get('poster'),
                caption=cap[:1024],
                reply_markup=InlineKeyboardMarkup(btn)
            )
            await asyncio.sleep(300)
            await delauto.delete()
        except (MediaEmpty, PhotoInvalidDimensions, WebpageMediaEmpty):
            pic = imdb.get('poster')
            poster = pic.replace('.jpg', "._V1_UX360.jpg")
            delau = await message.reply_photo(
                photo=poster,
                caption=cap[:1024],
                reply_markup=InlineKeyboardMarkup(btn)
            )
            await asyncio.sleep(300)
            await delau.delete()
        except Exception as e:
            logger.exception(e)
            audel = await message.reply_text(cap, reply_markup=InlineKeyboardMarkup(btn))
            await asyncio.sleep(300)
            await audel.delete()
    else:
        if HYPER_MODE:
            autodel = await message.reply_text(
                cap_text,
                reply_markup=InlineKeyboardMarkup(btn),
                parse_mode=enums.ParseMode.MARKDOWN,
                disable_web_page_preview=True
            )
        else:
            autodel = await message.reply_text(cap, reply_markup=InlineKeyboardMarkup(btn))

        await asyncio.sleep(300)
        await autodel.delete()

    if spoll:
        await msg.message.delete()

#SPELL CHECK RE EDITED BY GOUTHAMSER
async def advantage_spell_chok(client, msg):
    mv_id = msg.id
    mv_rqst = msg.text
    reqstr1 = msg.from_user.id if msg.from_user else 0
    reqstr = await client.get_users(reqstr1)
    settings = await get_settings(msg.chat.id)
    query = re.sub(
        r"\b(pl(i|e)*?(s|z+|ease|se|ese|(e+)s(e)?)|((send|snd|giv(e)?|gib)(\sme)?)|movie(s)?|new|latest|br((o|u)h?)*|^h(e|a)?(l)*(o)*|mal(ayalam)?|t(h)?amil|file|that|find|und(o)*|kit(t(i|y)?)?o(w)?|thar(u)?(o)*w?|kittum(o)*|aya(k)*(um(o)*)?|full\smovie|any(one)|with\ssubtitle(s)?)",
        "", msg.text, flags=re.IGNORECASE)
    query = query.strip() + " movie"
    try:
        movies = await get_poster(mv_rqst, bulk=True)
    except Exception as e:
        logger.exception(e)
        reqst_gle = mv_rqst.replace(" ", "+")
        button = [[
                 InlineKeyboardButton('KAN', 'ksp'),
                 InlineKeyboardButton('ENG', 'esp'),
                 InlineKeyboardButton('MAL', 'msp'),
                 InlineKeyboardButton('HIN', 'hsp'),
                 InlineKeyboardButton('TAM', 'tsp')
        ],[
                 InlineKeyboardButton('🔍 ɢᴏᴏɢʟᴇ 🔎', url=f"https://www.google.com/search?q={reqst_gle}")
             ]]
        
        k = await msg.reply_text(
            text=script.SPOLL_NOT_FND,
            reply_markup=InlineKeyboardMarkup(button),
            reply_to_message_id=msg.id
        )
        await asyncio.sleep(45)
        await k.delete()      
        return
    movielist = []
    if not movies:
        reqst_gle = mv_rqst.replace(" ", "+")
        button = [[
                 InlineKeyboardButton('KAN', 'ksp'),
                 InlineKeyboardButton('ENG', 'esp'),
                 InlineKeyboardButton('MAL', 'msp'),
                 InlineKeyboardButton('HIN', 'hsp'),
                 InlineKeyboardButton('TAM', 'tsp')
        ],[
                 InlineKeyboardButton('🔍 ɢᴏᴏɢʟᴇ 🔎', url=f"https://www.google.com/search?q={reqst_gle}")
             ]]
        
        k = await msg.reply_text(
            text=script.SPOLL_NOT_FND, 
            reply_markup=InlineKeyboardMarkup(button),
            reply_to_message_id=msg.id
        )
        await asyncio.sleep(60)
        await k.delete()
        return
    movielist = [movie.get('title') for movie in movies]
    SPELL_CHECK[mv_id] = movielist
    btn = [
        [
            InlineKeyboardButton(
                text=movie_name.strip(),
                callback_data=f"spol#{reqstr1}#{k}",
            )
        ]
        for k, movie_name in enumerate(movielist)
    ]
    btn.append([InlineKeyboardButton(text="✘ ᴄʟᴏsᴇ ✘", callback_data=f'spol#{reqstr1}#close_spellcheck')])
    spell_check_del = await msg.reply_text(
        text="<b>Sᴘᴇʟʟɪɴɢ Mɪꜱᴛᴀᴋᴇ Bʀᴏ ‼️\n\nᴅᴏɴ'ᴛ ᴡᴏʀʀʏ 😊 Cʜᴏᴏꜱᴇ ᴛʜᴇ ᴄᴏʀʀᴇᴄᴛ ᴏɴᴇ ʙᴇʟᴏᴡ 👇</b>",
        reply_markup=InlineKeyboardMarkup(btn),
        reply_to_message_id=msg.id
    )
    await asyncio.sleep(180)
    await spell_check_del.delete()


async def result_language_menu(client, query):
    key = query.data.split(":", 1)[1]
    if key not in BUTTONS:
        return await query.answer("Search expired. Please search again.", show_alert=True)
    langs = [
        ("Kannada", "KAN"), ("English", "ENG"),
        ("Malayalam", "MAL"), ("Hindi", "HIN"),
        ("Tamil", "TAM"), ("Telugu", "TEL"),
        ("Bengali", "BEN"), ("Marathi", "MAR"),
    ]
    rows = [[InlineKeyboardButton("👇 SELECT YOUR LANGUAGES 👇", callback_data="pages")]]
    for full, short in langs:
        rows.append([
            InlineKeyboardButton(full, callback_data=f"resultapply:{key}:lang:{short}"),
            InlineKeyboardButton(short, callback_data=f"resultapply:{key}:lang:{short}"),
        ])
    rows.append([InlineKeyboardButton("« BACK TO RESULTS", callback_data=f"resultback:{key}")])
    try:
        await query.message.edit_reply_markup(InlineKeyboardMarkup(rows))
    except MessageNotModified:
        pass
    await query.answer("Choose a language")


@Client.on_callback_query(filters.regex(r"^resultquality:"))
async def result_quality_menu(client, query):
    key = query.data.split(":", 1)[1]
    if key not in BUTTONS:
        return await query.answer("Search expired. Please search again.", show_alert=True)
    qualities = ("2160p", "1440p", "1080p", "720p", "540p", "480p", "360p", "Other")
    rows = [[InlineKeyboardButton("👇 SELECT YOUR QUALITY 👇", callback_data="pages")]]
    for i in range(0, len(qualities), 2):
        rows.append([InlineKeyboardButton(q, callback_data=f"resultapply:{key}:quality:{q}") for q in qualities[i:i + 2]])
    rows.append([InlineKeyboardButton("« BACK TO RESULTS", callback_data=f"resultback:{key}")])
    try:
        await query.message.edit_reply_markup(InlineKeyboardMarkup(rows))
    except MessageNotModified:
        pass
    await query.answer("Choose a quality")


@Client.on_callback_query(filters.regex(r"^resultback:"))
async def result_back(client, query):
    key = query.data.split(":", 1)[1]
    if key not in BUTTONS:
        return await query.answer("Search expired. Please search again.", show_alert=True)
    keyboard = RESULT_KEYBOARDS.get(key)
    if not keyboard:
        return await query.answer("Search results expired. Please search again.", show_alert=True)
    try:
        await query.message.edit_reply_markup(InlineKeyboardMarkup(keyboard))
    except MessageNotModified:
        pass
    await query.answer("Back to results")


@Client.on_callback_query(filters.regex(r"^resultapply:"))
async def result_apply_filter(client, query):
    parts = query.data.split(":", 3)
    if len(parts) != 4:
        return await query.answer("Invalid filter.", show_alert=True)
    key, kind, value = parts[1], parts[2], parts[3]
    search = BUTTONS.get(key)
    if not search:
        return await query.answer("Search expired. Please search again.", show_alert=True)

    try:
        state = RESULT_STATE.setdefault(key, {"search": search, "filtered_files": None, "current_files": []})
        candidates = state.get("base_files")
        if candidates is None:
            candidates, _, _ = await get_search_results(search, max_results=1000, offset=0, filter=True)
            if not candidates:
                candidates, _, _ = await ai_aware_search(search, offset=0, filter=True)
            candidates = list(candidates or [])
            state["base_files"] = candidates
        if not candidates:
            return await query.answer("No files found for this search.", show_alert=True)

        active_filters = dict(state.get("active_filters") or {})
        history = list(state.get("filter_history") or [])
        previous_filters = dict(active_filters)
        active_filters[kind] = value

        aliases = {
            "BEN": ("bengali", "bangla", "ben", "bn"),
            "ENG": ("english", "eng", "en"),
            "HIN": ("hindi", "hin", "hi"),
            "KAN": ("kannada", "kanada", "kannad", "kann", "kan", "kn"),
            "MAL": ("malayalam", "mal", "mly", "ml"),
            "MAR": ("marathi", "mar", "mr"),
            "TAM": ("tamil", "tam", "ta"),
            "TEL": ("telugu", "tel", "te"),
        }
        quality_pattern = re.compile(r"(?<!\d)(2160p|1440p|1080p|720p|540p|480p|360p|4k|uhd)(?!\d)", re.I)

        def matches(item, filters_to_apply):
            # Search across BOTH file_name and caption
            name = _get_combined_media_text(item).lower()
            for filter_kind, filter_value in filters_to_apply.items():
                if filter_kind == "lang":
                    terms = aliases.get(filter_value, (filter_value.lower(),))
                    if not any(re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", name) for term in terms):
                        return False
                elif filter_kind == "quality":
                    if filter_value == "Other":
                        if quality_pattern.search(name):
                            return False
                    elif not (re.search(rf"(?<!\d){re.escape(filter_value)}(?!\d)", name, re.I)
                              or (filter_value == "2160p" and re.search(r"\b4k\b|\buhd\b", name, re.I))):
                        return False
            return True

        filtered = [item for item in candidates if matches(item, active_filters)]
        if not filtered:
            label_map = {"BEN": "Bengali", "ENG": "English", "HIN": "Hindi", "KAN": "Kannada",
                         "MAL": "Malayalam", "MAR": "Marathi", "TAM": "Tamil", "TEL": "Telugu"}
            label = label_map.get(value, value) if kind == "lang" else value
            return await query.answer(
                f"No {label} files match the current filters. Try another language/quality or press Restart.",
                show_alert=True,
            )

        history.append(previous_filters)
        state.update({
            "search": search,
            "base_files": candidates,
            "active_filters": active_filters,
            "filter_history": history,
            "filtered_files": filtered,
            "current_files": filtered[:10],
            "offset": 0,
            "total": len(filtered),
            "filter_kind": kind,
            "filter_value": value,
        })
        keyboard = _build_filter_keyboard(key, query.from_user.id, filtered, 0)
        RESULT_KEYBOARDS[key] = list(keyboard)
        await query.message.edit_reply_markup(InlineKeyboardMarkup(keyboard))
        summary = " + ".join(active_filters.values())
        await query.answer(f"{len(filtered)} files: {summary}"[:200])
    except Exception as exc:
        logger.exception("Result filter failed: %s", exc)
        return await query.answer("Could not apply this filter. Please try again.", show_alert=True)


def _build_filter_keyboard(key, requester_id, files, offset):
    state = RESULT_STATE.get(key, {})
    key_mode = bool(state.get("key_mode", False))
    prefix = state.get("prefix", "files")
    page_files = files[offset:offset + 10]
    rows = [
        [
            InlineKeyboardButton("📤 SEND ALL", callback_data=f"resultall:{key}"),
            InlineKeyboardButton("🌐 LANGUAGE", callback_data=f"resultlang:{key}"),
            InlineKeyboardButton("🎞 QUALITY", callback_data=f"resultquality:{key}"),
        ],
        _key_toggle_row(key, key_mode=key_mode),
    ]
    for file in page_files:
        rows.append(_build_file_button_row(file, prefix, key_mode=key_mode))
    total_pages = max(1, math.ceil(len(files) / 10))
    nav = []
    if offset > 0:
        nav.append(InlineKeyboardButton("◀️ BACK", callback_data=f"next_{requester_id}_{key}_{max(0, offset - 10)}"))
    nav.append(InlineKeyboardButton(f"📃 {offset // 10 + 1} / {total_pages}", callback_data="pages"))
    if offset + 10 < len(files):
        nav.append(InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{requester_id}_{key}_{offset + 10}"))
    rows.append(nav)
    rows.append([
        InlineKeyboardButton("« BACK", callback_data=f"resultundo:{key}"),
        InlineKeyboardButton("♻️ RESTART", callback_data=f"resultreset:{key}"),
    ])
    return rows


def _custom_caption_for_media(media):
    title = getattr(media, "file_name", None) or ""
    size = get_size(getattr(media, "file_size", 0) or 0)
    caption = getattr(media, "caption", None)
    if CUSTOM_FILE_CAPTION:
        try:
            caption = CUSTOM_FILE_CAPTION.format(
                file_name=title,
                file_size=size,
                file_caption=caption or "",
            )
        except Exception:
            logger.exception("Could not format CUSTOM_FILE_CAPTION for SEND ALL")
    return caption if caption is not None else title


@Client.on_callback_query(filters.regex(r"^resultall:"))
async def result_send_all(client, query):
    key = query.data.split(":", 1)[1]
    if key not in BUTTONS:
        return await query.answer("Search expired. Please search again.", show_alert=True)
    state = RESULT_STATE.get(key, {})
    files = state.get("current_files")
    if files is None:
        files, _, _ = await get_search_results(BUTTONS[key], max_results=10, offset=0, filter=True)
    if not files:
        return await query.answer("No files on this page to send.", show_alert=True)
    await query.answer(f"Sending {len(files[:10])} files from this page…")
    sent = 0
    for media in files[:10]:
        try:
            await client.send_cached_media(
                chat_id=query.from_user.id,
                file_id=media.file_id,
                caption=_custom_caption_for_media(media),
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Generate Stream / Download", callback_data=f"streamlinks#{media.file_id}")]]),
            )
            sent += 1
        except FloodWait as e:
            await asyncio.sleep(e.value)
            try:
                await client.send_cached_media(
                    chat_id=query.from_user.id,
                    file_id=media.file_id,
                    caption=_custom_caption_for_media(media),
                )
                sent += 1
            except Exception as exc:
                logger.warning("Unable to send result file: %s", exc)
        except Exception as exc:
            logger.warning("Unable to send result file: %s", exc)
    if sent == 0:
        await query.answer("Could not send files. Start the bot in your private chat and try again.", show_alert=True)


@Client.on_callback_query(filters.regex(r"^resultundo:"))
async def result_undo_filter(client, query):
    key = query.data.split(":", 1)[1]
    state = RESULT_STATE.get(key)
    if not state or not state.get("filtered_files"):
        return await query.answer("No previous filter state. Press Restart to clear filters.", show_alert=True)
    history = list(state.get("filter_history") or [])
    if history:
        state["active_filters"] = history.pop()
        state["filter_history"] = history
    else:
        state["active_filters"] = {}
    active = state.get("active_filters") or {}
    base_files = state.get("base_files") or []
    if active:
        aliases = {
            "BEN": ("bengali", "bangla", "ben", "bn"), "ENG": ("english", "eng", "en"),
            "HIN": ("hindi", "hin", "hi"), "KAN": ("kannada", "kanada", "kannad", "kann", "kan", "kn"),
            "MAL": ("malayalam", "mal", "mly", "ml"), "MAR": ("marathi", "mar", "mr"),
            "TAM": ("tamil", "tam", "ta"), "TEL": ("telugu", "tel", "te"),
        }
        qpat = re.compile(r"(?<!\d)(2160p|1440p|1080p|720p|540p|480p|360p|4k|uhd)(?!\d)", re.I)
        filtered = []
        for item in base_files:
            # Search across BOTH file_name and caption
            name = _get_combined_media_text(item).lower()
            ok = True
            for kind, value in active.items():
                if kind == "lang" and not any(re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", name) for t in aliases.get(value, (value.lower(),))):
                    ok = False; break
                if kind == "quality":
                    if value == "Other" and qpat.search(name): ok = False; break
                    if value != "Other" and not (re.search(rf"(?<!\d){re.escape(value)}(?!\d)", name, re.I) or (value == "2160p" and re.search(r"\b4k\b|\buhd\b", name, re.I))):
                        ok = False; break
            if ok: filtered.append(item)
    else:
        filtered = base_files
    state.update({"filtered_files": filtered, "current_files": filtered[:10], "offset": 0, "total": len(filtered)})
    keyboard = _build_filter_keyboard(key, query.from_user.id, filtered, 0)
    RESULT_KEYBOARDS[key] = list(keyboard)
    try:
        await query.message.edit_reply_markup(InlineKeyboardMarkup(keyboard))
    except MessageNotModified:
        pass
    await query.answer("Previous filter restored" if active else "All filters cleared")


@Client.on_callback_query(filters.regex(r"^resultreset:"))
async def result_reset_filters(client, query):
    key = query.data.split(":", 1)[1]
    state = RESULT_STATE.get(key)
    if not state:
        return await query.answer("Search expired. Please search again.", show_alert=True)
    base_files = state.get("base_files")
    if base_files is None:
        base_files, _, _ = await get_search_results(BUTTONS.get(key, state.get("search", "")), max_results=1000, offset=0, filter=True)
        base_files = list(base_files or [])
    state.update({"base_files": base_files, "active_filters": {}, "filter_history": [], "filtered_files": None,
                  "current_files": base_files[:10], "offset": 0, "total": len(base_files), "filter_kind": None, "filter_value": None})
    keyboard = _build_filter_keyboard(key, query.from_user.id, base_files, 0)
    RESULT_KEYBOARDS[key] = list(keyboard)
    try:
        await query.message.edit_reply_markup(InlineKeyboardMarkup(keyboard))
    except MessageNotModified:
        pass
    await query.answer("Filters restarted")

async def manual_filters(client, message, text=False):
    group_id = message.chat.id
    name = text or message.text
    reply_id = message.reply_to_message.id if message.reply_to_message else message.id
    keywords = await get_filters(group_id)
    for keyword in reversed(sorted(keywords, key=len)):
        pattern = r"( |^|[^\w])" + re.escape(keyword) + r"( |$|[^\w])"
        if re.search(pattern, name, flags=re.IGNORECASE):
            reply_text, btn, alert, fileid = await find_filter(group_id, keyword)

            if reply_text:
                reply_text = reply_text.replace("\\n", "\n").replace("\\t", "\t")

            if btn is not None:
                try:
                    if fileid == "None":
                        if btn == "[]":
                            await client.send_message(
                                group_id, 
                                reply_text, 
                                disable_web_page_preview=True,
                                reply_to_message_id=reply_id)
                        else:
                            button = eval(btn)
                            await client.send_message(
                                group_id,
                                reply_text,
                                disable_web_page_preview=True,
                                reply_markup=InlineKeyboardMarkup(button),
                                reply_to_message_id=reply_id
                            )
                    elif btn == "[]":
                        await client.send_cached_media(
                            group_id,
                            fileid,
                            caption=reply_text or "",
                            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Generate Stream / Download", callback_data=f"streamlinks#{fileid}")]]),
                            reply_to_message_id=reply_id
                        )
                    else:
                        button = eval(btn)
                        await message.reply_cached_media(
                            fileid,
                            caption=reply_text or "",
                            reply_markup=InlineKeyboardMarkup(button),
                            reply_to_message_id=reply_id
                        )
                except Exception as e:
                    logger.exception(e)
                break
    else:
        return False
