"""Quality → audio → subtitles → ready callbacks (real provider options only).

Callback formats (all far below Telegram's 64-byte limit):
  mq_<token>_<i>   pick the i-th reported quality
  ma_<token>_<i>   pick the i-th reported audio label
  ms_<token>_<i>   pick the i-th subtitle track   (ms_<token>_n = no subtitles)
  mc_<token>_<q|a|s>  change one setting from the Ready card
  mgo_<token>      start the download with the selections in the session
"""

import asyncio
import logging

from wzgram import Client, filters

from animedl.core.state import user_episodes
from animedl.telegram import media_flow as mf
from animedl.telegram.rich_cards import download_status_card, show_card
from animedl.telegram.plugins.callbacks.helpers import check_fsub, send_fsub_prompt
import uikit
from animedl import ui

logger = logging.getLogger(__name__)

_EXPIRED = "❌ This selection expired. Open the episode again."
_NOT_YOURS = "❌ This selection belongs to another chat or has expired."


def media_flow_supported(url: str, preferred_source) -> bool:
    """Offer media options only where the download honours them."""
    from anime_sources import is_provider_url
    if preferred_source not in (None, "", "all"):
        return False
    if not isinstance(url, str) or url.startswith("catalog://"):
        return False
    try:
        return bool(is_provider_url(url))
    except Exception:
        return False


def _episode_label(user_id, ep_idx: int) -> str:
    entry = (user_episodes.get(user_id, {}).get("episodes") or [])[ep_idx]
    number = entry.get("number") or entry.get("ep_number") or (ep_idx + 1)
    return f"Episode {number}"


def _anime_title(user_id) -> str:
    data = user_episodes.get(user_id, {})
    return data.get("anime_title") or data.get("title") or "Anime"


async def _show_stage(client, callback_query, token, session, stage):
    user_id = callback_query.from_user.id
    card = mf.stage_card(
        stage, session, _anime_title(user_id), _episode_label(user_id, session["ep_idx"]),
    )
    markup = mf.keyboard(stage, token, session, session["ep_idx"])
    await show_card(client, callback_query, card, markup)


async def _advance(client, callback_query, token, session):
    stage = mf.next_stage(session)
    if stage == "ready":
        session["editing"] = False
    await _show_stage(client, callback_query, token, session, stage)


async def start_media_flow(client, callback_query, ep_idx: int, ep_url: str):
    """Resolve one episode through its provider and show the quality stage.

    A failed or empty provider response shows the reason and keeps the episode
    downloadable through the source's automatic choice (``dl_auto_``).
    """
    from anime_sources import provider_id_for_url
    from anime_sources.media import MediaUnavailable, resolve_media_options
    user_id = callback_query.from_user.id
    try:
        provider_id = provider_id_for_url(ep_url)
        options = await asyncio.to_thread(resolve_media_options, provider_id, ep_url)
    except Exception as exc:  # unknown provider URL or a resolver bug
        exc = exc if isinstance(exc, MediaUnavailable) else MediaUnavailable(
            f"{type(exc).__name__}: {exc}")
        logger.info("media options unavailable for %s: %s", ep_url, exc)
        card = download_status_card(
            "Could not read the video options from this source.<br>"
            f"Reason: <b>{uikit.esc(str(exc))[:200]}</b><br>"
            "Auto lets the downloader choose the best stream it can read.",
            title=f"⚠️ {_episode_label(user_id, ep_idx)}",
        )
        buttons = ui.kb(
            [ui.btn("Auto (best)", f"dl_auto_{ep_idx}", icon="▶️", color="success")],
            [ui.btn("Try again", f"ep_{ep_idx}", icon="🔄")],
            [ui.btn("Back", f"eps_page_{ep_idx // 20}", icon="🔙")],
        )
        await show_card(client, callback_query, card, buttons)
        return

    token = mf.create_session(user_id, ep_idx, ep_url, options)
    session = mf.get_session(token, user_id)
    await _advance(client, callback_query, token, session)


def _session_or_answer(token, user_id):
    return mf.get_session(token, user_id)


@Client.on_callback_query(filters.regex("^mq_"))
async def on_media_quality(client: Client, callback_query):
    parts = str(callback_query.data).split("_")
    token, index = parts[1], parts[2] if len(parts) > 2 else ""
    user_id = callback_query.from_user.id
    session = _session_or_answer(token, user_id)
    if session is None:
        return await callback_query.answer(_EXPIRED, show_alert=True)
    choices = mf.quality_choices(session["options"])
    try:
        session["quality"] = choices[int(index)]
    except (ValueError, IndexError):
        return await callback_query.answer("❌ That option is no longer available.", show_alert=True)
    await callback_query.answer()
    await _advance(client, callback_query, token, session)


@Client.on_callback_query(filters.regex("^ma_"))
async def on_media_audio(client: Client, callback_query):
    parts = str(callback_query.data).split("_")
    token, index = parts[1], parts[2] if len(parts) > 2 else ""
    user_id = callback_query.from_user.id
    session = _session_or_answer(token, user_id)
    if session is None:
        return await callback_query.answer(_EXPIRED, show_alert=True)
    labels = mf.audio_choices(session["options"])
    try:
        session["audio"] = labels[int(index)]
    except (ValueError, IndexError):
        return await callback_query.answer("❌ That option is no longer available.", show_alert=True)
    await callback_query.answer()
    await _advance(client, callback_query, token, session)


@Client.on_callback_query(filters.regex("^ms_"))
async def on_media_subtitles(client: Client, callback_query):
    parts = str(callback_query.data).split("_")
    token, index = parts[1], parts[2] if len(parts) > 2 else ""
    user_id = callback_query.from_user.id
    session = _session_or_answer(token, user_id)
    if session is None:
        return await callback_query.answer(_EXPIRED, show_alert=True)
    if index == "n":
        session["subtitle_urls"] = []
    else:
        tracks = mf.subtitle_choices(session["options"])
        try:
            session["subtitle_urls"] = [tracks[int(index)].url]
        except (ValueError, IndexError):
            return await callback_query.answer("❌ That option is no longer available.", show_alert=True)
    await callback_query.answer()
    await _advance(client, callback_query, token, session)


@Client.on_callback_query(filters.regex("^mc_"))
async def on_media_change(client: Client, callback_query):
    """Re-open one stage from the Ready card; the choice returns to Ready."""
    parts = str(callback_query.data).split("_")
    token, which = parts[1], parts[2] if len(parts) > 2 else ""
    user_id = callback_query.from_user.id
    session = _session_or_answer(token, user_id)
    if session is None:
        return await callback_query.answer(_EXPIRED, show_alert=True)
    stage = {"q": "quality", "a": "audio", "s": "subtitles"}.get(which)
    if stage is None:
        return await callback_query.answer("❌ Unknown option.", show_alert=True)
    session["editing"] = True
    await callback_query.answer()
    await _show_stage(client, callback_query, token, session, stage)


@Client.on_callback_query(filters.regex("^mgo_"))
async def on_media_start(client: Client, callback_query):
    if not await check_fsub(client, callback_query.from_user.id):
        await callback_query.answer("🔒 ᴘʟᴇᴀꜱᴇ ᴊᴏɪɴ ᴛʜᴇ ᴄʜᴀɴɴᴇʟ ꜰɪʀꜱᴛ!", show_alert=True)
        return await send_fsub_prompt(client, callback_query.message)
    parts = str(callback_query.data).split("_")
    token = parts[1] if len(parts) > 1 else ""
    user_id = callback_query.from_user.id
    session = _session_or_answer(token, user_id)
    if session is None:
        return await callback_query.answer(_EXPIRED, show_alert=True)
    if session["quality"] is None:
        return await callback_query.answer("Choose a quality first.", show_alert=True)
    if session["started"]:
        return await callback_query.answer("Already started.")
    # The episode list may have been replaced since this card was made (a new
    # search).  Refuse rather than download a different episode by index.
    entries = user_episodes.get(user_id, {}).get("episodes") or []
    ep_idx = session["ep_idx"]
    if not (0 <= ep_idx < len(entries)) or entries[ep_idx].get("url") != session["ep_url"]:
        mf.discard_session(token)
        return await callback_query.answer(
            "This episode list changed. Open the episode again.", show_alert=True)
    session["started"] = True
    await callback_query.answer()

    from animedl.telegram.plugins.callbacks.download import start_episode_download
    # A started card stays locked, so a repeat tap cannot queue a second copy.
    # To retry, the user goes Back to the episode, which opens a new session.
    started = await start_episode_download(
        client, callback_query, session["quality"], ep_idx,
        media_choice=mf.media_choice(session),
    )
    if started is False:
        # Refused before anything started (e.g. another copy is running, or
        # access changed): unlock this card so the user can try again.
        session["started"] = False
