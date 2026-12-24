"""Personal anime and media preferences for each Telegram user.

Premium and the 18+ opt-in keep their existing permission model.  The other
controls are personal preferences stored in the same Mongo user document; they
do not change the owner's global leech settings.
"""
import html
import logging

from wzgram import Client, filters
from wzgram.enums import ButtonStyle
from wzgram.types import InlineKeyboardMarkup

from animedl.button import Button as InlineKeyboardButton
from animedl.telegram.decorators import check_ban
from config import VERSION, as_bool

logger = logging.getLogger(__name__)


def _source_choices() -> list[tuple[str, str]]:
    from anime_sources.base import SOURCE_CYCLE, SOURCE_NAMES
    choices = [("all", "All sources")]
    choices.extend(
        (key, SOURCE_NAMES.get(key, key))
        for key in SOURCE_CYCLE
    )
    # Optional self-hosted providers are shown only when configured.
    import os
    if os.getenv("ANIMEDL_CONSUMET_URL"):
        choices.append(("consumet", SOURCE_NAMES.get("consumet", "Consumet")))
    if os.getenv("ANIMEDL_ANIWATCH_URL"):
        choices.append(("aniwatchapi", SOURCE_NAMES.get("aniwatchapi", "Aniwatch API")))
    return choices


def _source_name(key) -> str:
    return dict(_source_choices()).get(str(key or "all"), "All sources")


def _default_media() -> dict:
    from leechbot.utility.preferences import DEFAULTS
    return dict(DEFAULTS)


async def _load_prefs(user_id: int) -> dict:
    nsfw, premium, until = False, False, ""
    source, mapping = "all", True
    media = _default_media()
    try:
        from animedl.core.database import db
        from leechbot.utility import preferences

        nsfw = as_bool(await db.get_user_setting(user_id, "show_nsfw", False))
        premium = await db.is_premium(user_id)
        if premium:
            until = await db.premium_until(user_id)

        # Personal values take precedence; the old user-0 values are only a
        # compatibility fallback for existing owner configurations.
        source = await db.get_user_setting(user_id, "active_source", None)
        if source is None:
            source = await db.get_user_setting(0, "active_source", "all") or "all"
        mapping = await db.get_user_setting(user_id, "mapping_batch_mode", None)
        if mapping is None:
            mapping = await db.get_user_setting(0, "mapping_batch_mode", True)
        saved = await db.get_user_setting(user_id, preferences.STORAGE_KEY, {})
        media = preferences.preference_values(user_id, saved)
    except Exception as exc:
        logger.info("usettings: db unavailable (%s)", exc)
    return {
        "nsfw": nsfw, "premium": premium, "until": until,
        "source": source or "all", "mapping": as_bool(mapping),
        "media": media,
    }


def _button(text: str, data: str, style=ButtonStyle.DEFAULT):
    return InlineKeyboardButton(text, callback_data=data, style=style)


def _settings_markup(prefs: dict) -> InlineKeyboardMarkup:
    """Compact personal settings menu; callback ids remain stable."""
    if prefs["premium"]:
        state = "ON" if prefs["nsfw"] else "OFF"
        rows = [[_button(
            f"🔞 18+ anime sources: {state}", "us_nsfw",
            ButtonStyle.SUCCESS if prefs["nsfw"] else ButtonStyle.PRIMARY,
        )]]
    else:
        rows = [[_button(
            "💎 18+ anime sources — Premium only", "us_premupsell",
            ButtonStyle.SUCCESS,
        )]]
    media = prefs.get("media") or _default_media()
    rows.extend([
        [_button("🎬 Media preferences", "us_media", ButtonStyle.PRIMARY)],
        [_button(f"🌐 Episode source: {_source_name(prefs.get('source'))}", "us_source")],
        [_button(f"🔗 Mapping: {'Batch' if prefs.get('mapping') else 'Single'}", "us_mapping")],
        [_button("❌ Close", "us_close", ButtonStyle.DANGER)],
    ])
    # Keep the media summary visible without adding another text-heavy screen.
    rows.insert(1, [_button(
        f"Output {str(media.get('video_out', 'mp4')).upper()} · "
        f"Pictures {media.get('file_picture_mode', 'Auto')} · "
        f"Metadata {'On' if media.get('metadata_enabled') else 'Off'}",
        "us_media",
    )])
    return InlineKeyboardMarkup(rows)


def _settings_text(prefs: dict) -> str:
    until = html.escape(str(prefs.get("until") or "")[:10])
    if prefs["premium"]:
        premium_line = f"💎 Premium: <b>active until {until or 'date unavailable'}</b>"
        source_line = f"🔞 18+ anime/hentai sources: <b>{'ON' if prefs['nsfw'] else 'OFF'}</b>"
        hint = "Tap a setting to change it; personal choices are saved to your account."
    else:
        premium_line = "💎 Premium: <b>not active</b> — /premium for info"
        source_line = "🔞 18+ anime/hentai sources: <b>Premium only</b>"
        hint = "Premium unlocks 18+ sources. Media and source preferences are available below."
    media = prefs.get("media") or _default_media()
    media_line = (
        f"🎬 Output: <b>{html.escape(str(media.get('video_out', 'mp4')).upper())}</b> · "
        f"Pictures: <b>{html.escape(str(media.get('file_picture_mode', 'Auto')))}</b> · "
        f"Metadata: <b>{'ON' if media.get('metadata_enabled') else 'OFF'}</b>"
    )
    return (
        f"<blockquote>⚙️ <b>Your settings</b> · AnimeDL v{VERSION}</blockquote>\n"
        f"<blockquote>{premium_line}\n{source_line}\n{media_line}</blockquote>\n"
        f"<i>{html.escape(hint)}</i>"
    )


def _settings_card(prefs: dict) -> str:
    """Rich settings panel; ``_settings_text`` remains for classic callers."""
    import uikit

    until = html.escape(str(prefs.get("until") or "")[:10])
    media = prefs.get("media") or _default_media()
    if prefs["premium"]:
        account_rows = [
            ("Premium", uikit.code(f"Active until {until or 'date unavailable'}")),
            ("18+ sources", uikit.code("ON" if prefs["nsfw"] else "OFF")),
        ]
        hint = "Tap any setting to change it. Your choices are saved to this account."
    else:
        account_rows = [
            ("Premium", uikit.code("Not active — /premium for info")),
            ("18+ sources", uikit.code("Premium only")),
        ]
        hint = "Premium unlocks 18+ sources. Personal media and source settings are below."
    rows = account_rows + [
        ("Output", uikit.code(str(media.get("video_out", "mp4")).upper())),
        ("File pictures", uikit.code(str(media.get("file_picture_mode", "Auto")))),
        ("Metadata", uikit.code("On" if media.get("metadata_enabled") else "Off")),
        ("Episode/feed source", uikit.code(_source_name(prefs.get("source")))),
        ("Mapping", uikit.code("Batch" if prefs.get("mapping") else "Single")),
    ]
    return uikit.panel(
        "⚙️ Your settings",
        uikit.kv(rows) + uikit.note(html.escape(hint)),
        level=3,
    )


def _media_card(prefs: dict) -> str:
    import uikit
    media = prefs.get("media") or _default_media()
    rows = [
        ("Upload", uikit.code(str(media.get("stream_upload", "media")).title())),
        ("Output container", uikit.code(str(media.get("video_out", "mp4")).upper())),
        ("File pictures", uikit.code(str(media.get("file_picture_mode", "Auto")))),
        ("Metadata", uikit.code("On" if media.get("metadata_enabled") else "Off")),
        ("Caption template", uikit.code(media.get("metadata_caption") or "automatic")),
    ]
    return uikit.panel(
        "🎬 Media preferences",
        uikit.kv(rows) + uikit.note(
            "MP4/MKV conversion and metadata are applied to anime uploads. "
            "Auto uses a saved picture or a video frame; Custom requires a saved picture; Off sends none."
        ),
        level=3,
    )


def _media_markup(prefs: dict) -> InlineKeyboardMarkup:
    media = prefs.get("media") or _default_media()
    fmt = str(media.get("video_out", "mp4")).lower()
    picture = str(media.get("file_picture_mode", "Auto"))
    metadata = bool(media.get("metadata_enabled"))
    upload = str(media.get("stream_upload", "media")).lower()
    return InlineKeyboardMarkup([
        [
            _button(f"{'✅ ' if upload == 'media' else ''}Video", "us_upload_video",
                    ButtonStyle.SUCCESS if upload == "media" else ButtonStyle.PRIMARY),
            _button(f"{'✅ ' if upload == 'document' else ''}Document", "us_upload_document",
                    ButtonStyle.SUCCESS if upload == "document" else ButtonStyle.PRIMARY),
        ],
        [
            _button(f"{'✅ ' if fmt == 'mp4' else ''}MP4", "us_format_mp4",
                    ButtonStyle.SUCCESS if fmt == "mp4" else ButtonStyle.PRIMARY),
            _button(f"{'✅ ' if fmt == 'mkv' else ''}MKV", "us_format_mkv",
                    ButtonStyle.SUCCESS if fmt == "mkv" else ButtonStyle.PRIMARY),
        ],
        [
            _button(f"{'✅ ' if picture == 'Auto' else ''}Auto", "us_picture_auto"),
            _button(f"{'✅ ' if picture == 'Custom' else ''}Custom", "us_picture_custom"),
            _button(f"{'✅ ' if picture == 'Off' else ''}Off", "us_picture_off"),
        ],
        [_button(f"🏷️ Metadata: {'On' if metadata else 'Off'}", "us_metadata",
                 ButtonStyle.SUCCESS if metadata else ButtonStyle.PRIMARY)],
        [
            _button("Caption: title", "us_caption_title"),
            _button("Caption: filename", "us_caption_file"),
            _button("Clear caption", "us_caption_clear"),
        ],
        [_button("❰ Back", "us_back")],
    ])


def _catalog_stats() -> tuple[int, int]:
    """Return (sources, 18+ sources) for the settings summary; safe to fail."""
    try:
        from animedl.scraper import catalog
        rows = catalog.source_rows(include_adult=True)
        return len(rows), sum(1 for row in rows if row.get("adult"))
    except Exception:
        return 0, 0


def _source_card(prefs: dict) -> str:
    import uikit
    total, adult_count = _catalog_stats()
    rows = [("Current", uikit.code(_source_name(prefs.get("source"))))]
    if total:
        rows.append(("Library", uikit.code(f"{total} sources · {adult_count} are 18+")))
    return uikit.panel(
        "🌐 Episode & feed source",
        uikit.kv(rows)
        + uikit.note("Use Choose search source for focused title searches, or Automatic / all sources for the full race. Download menus also offer a preferred provider."),
        level=3,
    )


def _source_markup(prefs: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button("🌐 Choose search source", "adl_source_search", ButtonStyle.PRIMARY)],
        [_button("🌐 All sources", "us_source_all", ButtonStyle.PRIMARY)],
        [_button("🔁 Next source", "us_source_next")],
        [_button("❰ Back", "us_back")],
    ])


async def _render(client, target, prefs: dict, view: str = "main"):
    from animedl.telegram.rich_cards import show_card
    if view == "media":
        return await show_card(client, target, _media_card(prefs), _media_markup(prefs))
    if view == "source":
        return await show_card(client, target, _source_card(prefs), _source_markup(prefs))
    return await show_card(client, target, _settings_card(prefs), _settings_markup(prefs))


async def _save_media(cq, values: dict) -> bool:
    from leechbot.utility import preferences
    saved = await preferences.save_preferences(cq.from_user.id, values)
    if not saved:
        # Do not claim a restart-safe save when the database is unavailable.
        await cq.answer("Could not save the preference; try again", show_alert=True)
    return saved


async def _save_user_setting(cq, key: str, value) -> bool:
    """Save a personal scalar setting, or report a disabled/unavailable DB."""
    from animedl.core.database import db
    if hasattr(db, "settings") and db.settings is None:
        await cq.answer("Preferences need MongoDB; try again later", show_alert=True)
        return False
    try:
        await db.set_user_setting(cq.from_user.id, key, value)
        return True
    except Exception as exc:
        logger.info("usettings save failed for %s: %s", key, exc)
        await cq.answer("Could not save the preference; try again", show_alert=True)
        return False


@Client.on_message(filters.private & filters.command("usettings"))
@check_ban
async def usettings_cmd(client: Client, message):
    prefs = await _load_prefs(message.from_user.id)
    await _render(client, message, prefs)


@Client.on_message(filters.private & filters.command("premium"))
@check_ban
async def premium_cmd(client: Client, message):
    prefs = await _load_prefs(message.from_user.id)
    from animedl.telegram.rich_cards import show_card
    await show_card(
        client, message, _premium_card(prefs, message.from_user.id),
        InlineKeyboardMarkup([[_button("❌ Close", "us_close", ButtonStyle.DANGER)]]),
    )


@Client.on_callback_query(filters.regex(r"^us_nsfw$"))
async def on_us_nsfw(client: Client, cq):
    prefs = await _load_prefs(cq.from_user.id)
    if not prefs["premium"]:
        return await cq.answer("💎 18+ sources need Premium — /premium for info", show_alert=True)
    new_value = not prefs["nsfw"]
    if not await _save_user_setting(cq, "show_nsfw", new_value):
        return
    prefs = await _load_prefs(cq.from_user.id)
    await cq.answer("🔞 18+ sources: " + ("ON" if new_value else "OFF"))
    await _render(client, cq, prefs)


@Client.on_callback_query(filters.regex(
    r"^us_(media|source|back|mapping|format_mp4|format_mkv|upload_video|upload_document|"
    r"picture_auto|picture_custom|picture_off|metadata|caption_title|caption_file|caption_clear|"
    r"source_all|source_next)$"
))
async def on_us_controls(client: Client, cq):
    action = cq.data[len("us_"):]
    prefs = await _load_prefs(cq.from_user.id)
    if action == "media":
        return await _render(client, cq, prefs, "media")
    if action == "source":
        return await _render(client, cq, prefs, "source")
    if action == "back":
        return await _render(client, cq, prefs)
    if action == "mapping":
        value = not as_bool(prefs.get("mapping"))
        if not await _save_user_setting(cq, "mapping_batch_mode", value):
            return
        prefs = await _load_prefs(cq.from_user.id)
        await cq.answer(f"Mapping: {'Batch' if value else 'Single'}")
        return await _render(client, cq, prefs)
    if action in ("source_all", "source_next"):
        choices = _source_choices()
        if action == "source_all":
            value = "all"
        else:
            current = str(prefs.get("source") or "all")
            keys = [key for key, _ in choices]
            value = keys[(keys.index(current) + 1) % len(keys)] if current in keys else keys[0]
        if not await _save_user_setting(cq, "active_source", value):
            return
        prefs = await _load_prefs(cq.from_user.id)
        await cq.answer(f"Source: {_source_name(value)}")
        return await _render(client, cq, prefs, "source")

    media_values = {}
    if action == "format_mp4":
        media_values["video_out"] = "mp4"
    elif action == "format_mkv":
        media_values["video_out"] = "mkv"
    elif action in ("upload_video", "upload_document"):
        media_values["stream_upload"] = (
            "media" if action == "upload_video" else "document"
        )
    elif action.startswith("picture_"):
        media_values["file_picture_mode"] = action[len("picture_"):].capitalize()
    elif action == "metadata":
        media_values["metadata_enabled"] = not bool((prefs.get("media") or {}).get("metadata_enabled"))
        media_values["media_options_enabled"] = True
    elif action in ("caption_title", "caption_file", "caption_clear"):
        media_values["metadata_caption"] = {
            "caption_title": "{title}", "caption_file": "{filename}", "caption_clear": "",
        }[action]
        media_values["media_options_enabled"] = True
    if media_values:
        if not await _save_media(cq, media_values):
            return
        prefs = await _load_prefs(cq.from_user.id)
        await cq.answer("Media preference saved")
        return await _render(client, cq, prefs, "media")
    await cq.answer()


@Client.on_callback_query(filters.regex(r"^us_premupsell$"))
async def on_us_premupsell(client: Client, cq):
    await cq.answer("💎 18+ anime sources are Premium-only — /premium for info", show_alert=True)


@Client.on_callback_query(filters.regex(r"^us_close$"))
async def on_us_close(client: Client, cq):
    try:
        await cq.message.delete()
    except Exception:
        pass
    await cq.answer()


def _premium_card(prefs: dict, user_id: int) -> str:
    import uikit

    if prefs["premium"]:
        until = html.escape(str(prefs.get("until") or "")[:10])
        rows = [("Valid until", uikit.code(until or "date unavailable")),
                ("Unlocks", uikit.code("18+ anime/hentai sources"))]
    else:
        rows = [("Status", uikit.code("Not active")),
                ("Your ID", uikit.code(user_id)),
                ("Unlocks", uikit.code("18+ anime/hentai sources"))]
    return uikit.panel(
        "💎 AnimeDL Premium",
        uikit.kv(rows) + uikit.note("Ask the bot owner to activate it for your account."),
        level=3,
    )


def _premium_text(prefs: dict, user_id: int) -> str:
    if prefs["premium"]:
        until = html.escape(str(prefs.get("until") or "")[:10])
        return (
            "<blockquote>💎 <b>AnimeDL Premium active</b></blockquote>\n"
            f"<blockquote>✦ Valid until: <b>{until or 'date unavailable'}</b>\n"
            "✦ Unlocks: 🔞 18+ anime/hentai sources\n"
            "✦ Manage it: /usettings → Media preferences</blockquote>"
        )
    return (
        "<blockquote>💎 <b>AnimeDL Premium</b></blockquote>\n"
        "<blockquote>✦ Unlocks 🔞 18+ anime/hentai sources\n"
        "✦ Ask the bot owner to activate it for your account\n"
        f"✦ Your ID: <code>{user_id}</code></blockquote>\n"
        "<i>Contact the bot owner if you need help with Premium.</i>"
    )
