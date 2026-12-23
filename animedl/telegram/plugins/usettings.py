"""AnimeDL user preferences and premium status for anime/hentai sources."""
import html
import logging

from wzgram import Client, filters
from wzgram.enums import ButtonStyle
from wzgram.types import InlineKeyboardMarkup

from animedl.button import Button as InlineKeyboardButton
from animedl.telegram.decorators import check_ban
from config import VERSION, as_bool

logger = logging.getLogger(__name__)


async def _load_prefs(user_id: int) -> dict:
    nsfw, premium, until = False, False, ""
    try:
        from animedl.core.database import db
        nsfw = as_bool(await db.get_user_setting(user_id, "show_nsfw", False))
        premium = await db.is_premium(user_id)
        if premium:
            until = await db.premium_until(user_id)
    except Exception as exc:
        logger.info("usettings: db unavailable (%s)", exc)
    return {"nsfw": nsfw, "premium": premium, "until": until}


def _settings_markup(prefs: dict) -> InlineKeyboardMarkup:
    """Keep callback ids stable while making their purpose visually clear."""
    if prefs["premium"]:
        state = "ON" if prefs["nsfw"] else "OFF"
        rows = [[InlineKeyboardButton(
            f"🔞 18+ anime sources: {state}", callback_data="us_nsfw",
            style=ButtonStyle.SUCCESS if prefs["nsfw"] else ButtonStyle.PRIMARY,
        )]]
    else:
        rows = [[InlineKeyboardButton(
            "💎 18+ anime sources — Premium only", callback_data="us_premupsell",
            style=ButtonStyle.SUCCESS,
        )]]
    rows.append([InlineKeyboardButton(
        "❌ Close", callback_data="us_close", style=ButtonStyle.DANGER,
    )])
    return InlineKeyboardMarkup(rows)


def _settings_text(prefs: dict) -> str:
    until = html.escape(str(prefs.get("until") or "")[:10])
    if prefs["premium"]:
        premium_line = f"💎 Premium: <b>active until {until or 'date unavailable'}</b>"
        source_line = f"🔞 18+ anime/hentai sources: <b>{'ON' if prefs['nsfw'] else 'OFF'}</b>"
        hint = "Tap the 18+ button to change your preference."
    else:
        premium_line = "💎 Premium: <b>not active</b> — /premium for info"
        source_line = "🔞 18+ anime/hentai sources: <b>Premium only</b>"
        hint = "Premium unlocks 18+ sources. Ask the bot owner to activate it."
    return (
        f"<blockquote>⚙️ <b>Your settings</b> · AnimeDL v{VERSION}</blockquote>\n"
        f"<blockquote>{premium_line}\n{source_line}</blockquote>\n"
        f"<i>{hint}</i>"
    )


def _settings_card(prefs: dict) -> str:
    """Rich settings panel; ``_settings_text`` remains for classic callers."""
    import uikit

    until = html.escape(str(prefs.get("until") or "")[:10])
    if prefs["premium"]:
        rows = [
            ("Premium", uikit.code(f"Active until {until or 'date unavailable'}")),
            ("18+ sources", uikit.code("ON" if prefs["nsfw"] else "OFF")),
        ]
        hint = "Tap the 18+ button to change your preference."
    else:
        rows = [
            ("Premium", uikit.code("Not active — /premium for info")),
            ("18+ sources", uikit.code("Premium only")),
        ]
        hint = "Premium unlocks 18+ sources. Ask the bot owner to activate it."
    return uikit.panel(
        "⚙️ Your settings",
        uikit.kv(rows) + uikit.note(html.escape(hint)),
        level=3,
    )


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
        uikit.kv(rows) + uikit.note("Ask the bot owner if you need help with Premium."),
        level=3,
    )


def _premium_text(prefs: dict, user_id: int) -> str:
    if prefs["premium"]:
        until = html.escape(str(prefs.get("until") or "")[:10])
        return (
            "<blockquote>💎 <b>AnimeDL Premium active</b></blockquote>\n"
            f"<blockquote>✦ Valid until: <b>{until or 'date unavailable'}</b>\n"
            "✦ Unlocks: 🔞 18+ anime/hentai sources\n"
            "✦ Manage it: /usettings → 18+ toggle</blockquote>"
        )
    return (
        "<blockquote>💎 <b>AnimeDL Premium</b></blockquote>\n"
        "<blockquote>✦ Unlocks 🔞 18+ anime/hentai sources\n"
        "✦ Ask the bot owner to activate it for your account\n"
        f"✦ Your ID: <code>{user_id}</code></blockquote>\n"
        "<i>Contact the bot owner if you need help with Premium.</i>"
    )


@Client.on_message(filters.private & filters.command("usettings"))
@check_ban
async def usettings_cmd(client: Client, message):
    prefs = await _load_prefs(message.from_user.id)
    from animedl.telegram.rich_cards import show_card
    await show_card(client, message, _settings_card(prefs), _settings_markup(prefs))


@Client.on_message(filters.private & filters.command("premium"))
@check_ban
async def premium_cmd(client: Client, message):
    prefs = await _load_prefs(message.from_user.id)
    from animedl.telegram.rich_cards import show_card
    await show_card(
        client, message, _premium_card(prefs, message.from_user.id),
        InlineKeyboardMarkup([[InlineKeyboardButton(
            "❌ Close", callback_data="us_close", style=ButtonStyle.DANGER,
        )]]),
    )


@Client.on_callback_query(filters.regex(r"^us_nsfw$"))
async def on_us_nsfw(client: Client, cq):
    prefs = await _load_prefs(cq.from_user.id)
    if not prefs["premium"]:
        return await cq.answer("💎 18+ sources need Premium — /premium for info", show_alert=True)
    new_value = not prefs["nsfw"]
    try:
        from animedl.core.database import db
        await db.set_user_setting(cq.from_user.id, "show_nsfw", new_value)
    except Exception as exc:
        logger.info("usettings nsfw save failed: %s", exc)
    prefs = await _load_prefs(cq.from_user.id)
    await cq.answer("🔞 18+ sources: " + ("ON" if new_value else "OFF"))
    try:
        from animedl.telegram.rich_cards import show_card
        await show_card(client, cq, _settings_card(prefs), _settings_markup(prefs))
    except Exception:
        pass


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
