import re
import asyncio
import logging
import threading
import time

from wzgram import Client, filters
from wzgram.types import InlineKeyboardMarkup
from animedl.button import Button as InlineKeyboardButton
import uikit
from animedl.telegram.rich_cards import download_status_card, show_card
from richgram import rich_thinking

from animedl.core.state import user_episodes
from animedl.core import cancel as _cancel
from animedl.telegram import workflow as _wf
import config as _config
from animedl.telegram.download import (
    _handle_download, run_episode_batch, batch_error_summary, show_batch_status,
)
from animedl.telegram.pages import post_to_main_channel
from animedl.core.utils import chunk_list
from animedl.telegram.adult import adult_allowed
from config import *
from .helpers import check_fsub, send_fsub_prompt

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
#  Batch download
# ─────────────────────────────────────────────

@Client.on_callback_query(filters.regex("download_all_opts"))
async def on_download_all_opts(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    user_id = callback_query.from_user.id
    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return

    user_episodes[user_id].setdefault('selected_qualities', [])
    await show_quality_selection(client, callback_query)


async def show_quality_selection(client: Client, callback_query):
    user_id  = callback_query.from_user.id
    selected = user_episodes[user_id].get('selected_qualities', [])

    def btn(q, label):
        return f"✅ {label}" if q in selected else label

    buttons = [
        [
            InlineKeyboardButton(btn("360",  "360ᴘ"),          callback_data="tq_360"),
            InlineKeyboardButton(btn("480",  "480ᴘ"),          callback_data="tq_480"),
            InlineKeyboardButton(btn("720",  "720ᴘ"),          callback_data="tq_720"),
            InlineKeyboardButton(btn("1080", "1080ᴘ"),         callback_data="tq_1080")
        ],
        [InlineKeyboardButton(btn("auto", "ᴀᴜᴛᴏ (ʙᴇꜱᴛ)"),    callback_data="tq_auto")],
        [
            InlineKeyboardButton("✅ ᴅᴏɴᴇ",   callback_data="start_batch_dl"),
            InlineKeyboardButton("❌ ᴄᴀɴᴄᴇʟ", callback_data="adl_cancel")
        ]
    ]
    episode_count = len(user_episodes[user_id].get("episodes") or [])
    title = "📥 Batch download" if episode_count > 1 else "📥 Download"
    preferred = user_episodes[user_id].get("preferred_source") or "all"
    if preferred == "all":
        source_label = "Automatic / all sources"
    else:
        from anime_sources.base import SOURCE_NAMES
        source_label = SOURCE_NAMES.get(preferred, preferred)
    note = (
        "Select one or more qualities, then tap Done."
        if episode_count > 1 else
        "Choose a quality, then tap Done."
    ) + f"<br>Source: <b>{uikit.esc(source_label)}</b>"
    buttons.insert(2, [InlineKeyboardButton(
        f"🌐 Source: {str(source_label)[:38]}", callback_data="adl_source_download"
    )])
    await show_card(
        client, callback_query,
        uikit.panel(title, uikit.note(note), level=3),
        InlineKeyboardMarkup(buttons),
    )


@Client.on_callback_query(filters.regex("^tq_"))
async def on_toggle_quality(client: Client, callback_query):
    user_id = callback_query.from_user.id
    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return

    quality  = callback_query.data.split("_")[1]
    selected = user_episodes[user_id].setdefault('selected_qualities', [])

    if quality in selected:
        selected.remove(quality)
    else:
        selected.append(quality)

    await show_quality_selection(client, callback_query)


@Client.on_callback_query(filters.regex("start_batch_dl"))
async def on_start_batch_dl(client: Client, callback_query):
    user_id = callback_query.from_user.id
    direct_link = user_episodes.get(user_id, {}).get("direct_link", False)
    if not direct_link and not await check_fsub(client, user_id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return

    allow_adult = await adult_allowed(user_id)
    if user_episodes[user_id].get("adult") and not allow_adult:
        await callback_query.answer(
            "🔞 18+ access was revoked; download denied.", show_alert=True)
        return
    selected_qualities = user_episodes[user_id].get('selected_qualities', [])
    preferred_source = user_episodes[user_id].get("preferred_source")
    if preferred_source == "all":
        preferred_source = None
    if not selected_qualities:
        await callback_query.answer("⚠️ ᴘʟᴇᴀꜱᴇ ꜱᴇʟᴇᴄᴛ ᴀᴛ ʟᴇᴀꜱᴛ ᴏɴᴇ ǫᴜᴀʟɪᴛʏ!", show_alert=True)
        return

    episodes = user_episodes[user_id]['episodes']
    await callback_query.answer(f"📥 ꜱᴛᴀʀᴛɪɴɢ ʙᴀᴛᴄʜ ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴏʀ {len(episodes)} ᴇᴘɪꜱᴏᴅᴇꜱ...")
    await callback_query.message.delete()

    # Shared ordering (animedl.core.utils): 480p used to fall into the
    # unknown bucket and be tried after 1080p.
    from animedl.core.utils import sort_qualities
    selected_qualities = sort_qualities(selected_qualities)

    # Interactive downloads belong to the requesting chat.  Channel copies are
    # still handled by post_to_main_channel after the file is delivered here.
    target_chat = callback_query.message.chat.id
    status_msg = await show_card(
        client, callback_query.message.chat.id,
        download_status_card(
            f"<blockquote>🔄 <b>Batch download started</b>\n"
            f"Qualities: {uikit.esc(', '.join(selected_qualities))}\n"
            f"Episodes: {len(episodes)}</blockquote>"
        ) + rich_thinking(),
    )
    if status_msg is None:
        return
    batch_t0 = time.time()
    batch_ok = 0
    batch_fail = 0
    batch_errors = []

    chunk_size = 25
    for chunk_idx, ep_chunk in enumerate(chunk_list(episodes, chunk_size)):
        start_ep_num = chunk_idx * chunk_size + 1
        end_ep_num   = start_ep_num + len(ep_chunk) - 1
        ep_range_str = f"{start_ep_num}-{end_ep_num}"

        all_chunk_msgs = []
        quality_map    = {}

        for quality in selected_qualities:
            first_msg_id = None
            last_msg_id  = None

            batch_options = (
                {"preferred_source": preferred_source} if preferred_source else {}
            )
            results_list, ok_n, fail_n = await run_episode_batch(
                client, callback_query.message, ep_chunk, quality, target_chat,
                progress_msg=status_msg,
                name_override=user_episodes[user_id].get('anime_title'),
                allow_adult=allow_adult,
                request_user_id=user_id,
                **batch_options,
            )
            batch_ok += ok_n
            batch_fail += fail_n
            batch_errors.extend(getattr(results_list, "errors", []) or [])
            ep_msgs = [m for ms in results_list for m in ms]
            if ep_msgs:
                all_chunk_msgs.extend(ep_msgs)
                # uploads complete out of order under parallelism — sort ids
                # so the channel-index range is always ascending & correct
                _ids = sorted(m.id for m in ep_msgs)
                first_msg_id, last_msg_id = _ids[0], _ids[-1]

            if first_msg_id and last_msg_id:
                q_label = f"{quality}p" if quality.isdigit() else "ᴀᴜᴛᴏ"
                quality_map[q_label] = (
                    str(first_msg_id) if first_msg_id == last_msg_id
                    else f"{first_msg_id}-{last_msg_id}"
                )

        if all_chunk_msgs:
            ep_url = ep_chunk[0]['url']
            try:
                await post_to_main_channel(
                    client, ep_url, all_chunk_msgs, quality_map,
                    batch_ep_range=ep_range_str, user_id=callback_query.from_user.id,
                )
            except Exception as exc:
                # The files are already in the requester's chat.  A metadata
                # or channel-publishing failure must not abort the batch.
                logger.debug("Batch channel post failed: %s", exc, exc_info=True)

    _took = int(time.time() - batch_t0)
    try:
        _chat = await client.get_chat(target_chat)
        _where = f"📍 ꜰɪʟᴇꜱ ɪɴ: <b>{getattr(_chat, 'title', None) or getattr(_chat, 'first_name', target_chat)}</b>"
    except Exception:
        _where = f"📍 ꜰɪʟᴇꜱ ɪɴ: <code>{target_chat}</code>"
    _error_note = (
        f"\n<i>Last error: {uikit.esc(batch_error_summary(batch_errors))}</i>"
        if batch_errors else ""
    )
    if batch_ok:
        card = download_status_card(
            f"<blockquote>✅ <b>Batch download complete!</b>\n"
            f"📦 Episodes: ✅ {batch_ok}" + (f" · ❌ {batch_fail}" if batch_fail else "") +
            f"\n⏱ Took: {_took//60}m {_took%60:02d}s\n{_where}{_error_note}</blockquote>"
        )
    else:
        card = download_status_card(
            f"<blockquote>❌ <b>Batch failed — nothing was uploaded.</b>\n"
            f"⏱ After {_took//60}m {_took%60:02d}s\n"
            f"{_error_note}\n"
            "💡 Try again or pick another source from /settings.</blockquote>"
        )
    await show_batch_status(client, results_list, status_msg, card)

# ─────────────────────────────────────────────
#  Single episode download
# ─────────────────────────────────────────────

def _failure_card_html(detail) -> str:
    """Failure body: the real error when known, otherwise a generic hint."""
    if detail:
        return (
            "<blockquote>❌ <b>Download failed.</b>\n"
            f"{uikit.code(str(detail)[:300])}\n"
            "💡 Try another quality/source from /settings or retry in a minute.</blockquote>"
        )
    return (
        "<blockquote>❌ <b>Download failed.</b>\n"
        "💡 Try another quality/source from /settings or retry in a minute.</blockquote>"
    )


def _failure_markup(quality, ep_idx):
    """Actions under a failed download: retry the same episode, or pick another source."""
    from animedl import ui
    return ui.kb(
        [ui.btn("Retry", f"go_{quality}_{ep_idx}", icon="🔁", color="primary")],
        [ui.btn("Change source", "adl_source_download", icon="🌐")],
    )


def _parse_quality_callback(data: str):
    """``dl_<quality>_<idx>`` / ``go_<quality>_<idx>`` → (quality, idx) or None."""
    parts = str(data or "").split("_")
    try:
        return parts[1], int(parts[2])
    except (IndexError, TypeError, ValueError):
        return None


@Client.on_callback_query(filters.regex("^dl_"))
async def on_quality_pick(client: Client, callback_query):
    """Quality tapped: show the Ready card (Start download / Change).

    Nothing is downloaded until the user presses Start download.
    """
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    parsed = _parse_quality_callback(callback_query.data)
    if parsed is None:
        await callback_query.answer("❌ This download button is no longer valid.", show_alert=True)
        return
    quality, ep_idx = parsed
    user_id = callback_query.from_user.id
    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return
    entries = user_episodes[user_id].get("episodes") or []
    if not 0 <= ep_idx < len(entries):
        await callback_query.answer("❌ This episode is no longer available.", show_alert=True)
        return
    if user_episodes[user_id].get("adult") and not await adult_allowed(user_id):
        await callback_query.answer("🔞 18+ access was revoked; download denied.", show_alert=True)
        return

    ep_data = entries[ep_idx]
    number = ep_data.get("number") or ep_data.get("ep_number")
    anime_title = user_episodes[user_id].get("anime_title") or user_episodes[user_id].get("title")
    card = download_status_card(
        _wf.ready_body(
            anime_title,
            f"Episode {number}" if number is not None else "",
            quality,
        ),
        title="✔️ Ready to download",
    )
    await show_card(
        client, callback_query, card, _wf.ready_keyboard(quality, ep_idx),
    )
    try:
        await callback_query.answer()
    except Exception:
        pass


@Client.on_callback_query(filters.regex("^dlcancel_"))
async def on_download_cancel(client: Client, callback_query):
    """Cancel button on a live transfer card."""
    token_id = str(callback_query.data or "").split("_", 1)[-1]
    user_id = callback_query.from_user.id
    result = _cancel.request_cancel(
        token_id, user_id, is_owner=user_id == _config.OWNER_ID,
    )
    messages = {
        "ok": "⛔ Cancelling… stopping the download.",
        "forbidden": "❌ Only the person who started this download can cancel it.",
        "gone": "This transfer already finished.",
    }
    try:
        await callback_query.answer(messages.get(result, "Unavailable."),
                                    show_alert=result != "ok")
    except Exception:
        pass


@Client.on_callback_query(filters.regex("^go_"))
async def on_download_quality(client: Client, callback_query):
    """Start download pressed on the Ready card."""
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)

    parsed = _parse_quality_callback(callback_query.data)
    if parsed is None:
        await callback_query.answer("❌ This download button is no longer valid.", show_alert=True)
        return
    quality, ep_idx = parsed
    return await start_episode_download(client, callback_query, quality, ep_idx)


# Episodes that have a download in progress, keyed by (user id, episode URL).
# A second Start for the same episode, from any card, is refused so two copies
# never run at once.
_ACTIVE_EPISODES: set = set()
_ACTIVE_LOCK = threading.Lock()


def _episode_key(user_id, ep_idx):
    entries = (user_episodes.get(user_id) or {}).get("episodes") or []
    if not isinstance(ep_idx, int) or not 0 <= ep_idx < len(entries):
        return None
    url = entries[ep_idx].get("url")
    return (user_id, url) if url else None


async def start_episode_download(client, callback_query, quality, ep_idx, media_choice=None):
    """Start one episode download.  ``media_choice`` carries real audio/subtitle
    selections from the media flow; ``None`` keeps the legacy behaviour.

    Returns True when a download was started, False when it was refused (an
    early refusal leaves the caller free to retry)."""
    user_id = callback_query.from_user.id
    key = _episode_key(user_id, ep_idx)
    if key is None:
        return await _start_episode_download(client, callback_query, quality, ep_idx, media_choice)
    with _ACTIVE_LOCK:
        busy = key in _ACTIVE_EPISODES
        if not busy:
            _ACTIVE_EPISODES.add(key)
    if busy:
        try:
            await callback_query.answer(
                "⏳ This episode is already downloading.", show_alert=True)
        except Exception:
            pass
        return False
    try:
        return await _start_episode_download(client, callback_query, quality, ep_idx, media_choice)
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_EPISODES.discard(key)


async def _start_episode_download(client, callback_query, quality, ep_idx, media_choice=None):
    """Body of :func:`start_episode_download`.  Returns True once a download was
    attempted, False when it was refused before anything started."""
    user_id = callback_query.from_user.id

    if user_id not in user_episodes:
        await callback_query.answer("❌ ꜱᴇꜱꜱɪᴏɴ ᴇxᴘɪʀᴇᴅ.")
        return False
    entries = user_episodes[user_id].get("episodes") or []
    if not 0 <= ep_idx < len(entries):
        await callback_query.answer("❌ This episode is no longer available.", show_alert=True)
        return False

    allow_adult = await adult_allowed(user_id)
    if user_episodes[user_id].get("adult") and not allow_adult:
        await callback_query.answer(
            "🔞 18+ access was revoked; download denied.", show_alert=True)
        return False
    ep_data = user_episodes[user_id]['episodes'][ep_idx]
    ep_url = ep_data['url']
    preferred_source = user_episodes[user_id].get("preferred_source")
    if preferred_source == "all":
        preferred_source = None
    download_options = {}
    episode_number = ep_data.get("number") or ep_data.get("ep_number")
    if episode_number is not None:
        download_options["ep_num_override"] = episode_number
    if preferred_source:
        download_options["preferred_source"] = preferred_source
    status_msg = await show_card(
        client, callback_query.message,
        download_status_card("<blockquote>🔄 Preparing download...</blockquote>")
        + rich_thinking(),
    )
    if status_msg is None:
        return False
    target_chat = callback_query.message.chat.id
    uploaded_msgs, _ = await _handle_download(
        client, callback_query.message, ep_url,
        status_msg, quality=quality, chat_id=target_chat,
        # the human show title from search — doubles as the engine's
        # cross-source-recovery name when the source API is throttled
        name_override=user_episodes[user_id].get('anime_title'),
        allow_adult=allow_adult,
        request_user_id=user_id,
        thumbnail=user_episodes[user_id].get("cover") or ep_data.get("thumbnail") or "",
        **({"media_choice": media_choice} if media_choice else {}),
        **download_options,
    )

    if uploaded_msgs:
        quality_map = {}
        for msg in uploaded_msgs:
            match = re.search(r'\[(\d+p)\]', msg.caption or "")
            if match:
                quality_map[match.group(1)] = msg.id
            else:
                quality_map[quality] = msg.id
        try:
            await post_to_main_channel(
                client, ep_url, uploaded_msgs, quality_map,
                user_id=callback_query.from_user.id,
            )
        except Exception as exc:
            # Delivery to the requester is complete even if the optional
            # channel post or AniList enrichment is unavailable.
            logger.debug("Episode channel post failed: %s", exc, exc_info=True)
    else:
        # silent-death fix: without this the user's "preparing download…"
        # message sat forever on total failure
        try:
            await show_card(
                client, status_msg,
                download_status_card(
                    _failure_card_html(getattr(uploaded_msgs, "error", None)),
                ),
                _failure_markup(quality, ep_idx),
                edit=True,
            )
        except Exception:
            pass

    # ── Continue-watching: record for /history ──
    try:
        from anime_sources import next_episode_url as _next_url
        from animedl.core.database import db as _db
        ep_num = str(ep_data.get("number") or (ep_idx + 1))
        await _db.add_history(
            callback_query.from_user.id,
            title=user_episodes[user_id].get("title", ""),
            episode_url=ep_url,
            next_url=_next_url(ep_url) or "",
            ep_num=ep_num,
        )
    except Exception:
        pass

    return True
