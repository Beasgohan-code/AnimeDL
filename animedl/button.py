"""Shared semantic button colours for the anime and leech interfaces.

Telegram exposes four native inline-button colours.  Keep navigation neutral,
use blue for the main action, green for positive/premium actions, and red only
for destructive actions.  Callback data is deliberately left untouched.
"""
from wzgram.types import InlineKeyboardButton as PyroButton
from wzgram.enums import ButtonStyle


_DANGER_WORDS = (
    "close", "cancel", "delete", "del ", "del_", "remove", "rem_", "clear",
    "abort", "stop", "fail", "ban", "adl_close", "us_close",
    "❌", "✖", "🗑", "⛔", "➖",
)
_SUCCESS_WORDS = (
    "done", "download", "success", "confirm", "save", "enable", "unban",
    "add fav", "add favour", "✅", "✔", "📥", "⬇", "💎", "premium",
    "❤", "♥",
)
_PRIMARY_WORDS = (
    "start", "search", "help", "play", "open", "refresh", "reconnect",
    "settings", "admin", "ongoing", "add ", "➕", "📊", "⚙", "🔍",
)
_BACK_WORDS = ("back", "previous", "prev", "⬅", "🔙", "❰", "return")
# The existing templates use small-caps lettering for a compact visual style.
# Fold it before matching so "ᴄʟᴏꜱᴇ" and "ᴅᴏᴡɴʟᴏᴀᴅ" remain semantic.
_SMALL_CAPS = str.maketrans({
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ꜰ": "f",
    "ғ": "f", "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j", "ᴋ": "k",
    "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴎ": "n", "ᴏ": "o", "ǫ": "o",
    "ᴘ": "p", "ʀ": "r", "ᴚ": "r", "ꜱ": "s", "ᴛ": "t", "ᴜ": "u",
    "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z",
})

_STYLE_NAMES = {
    "default": ButtonStyle.DEFAULT,
    "neutral": ButtonStyle.DEFAULT,
    "secondary": ButtonStyle.DEFAULT,
    "link": ButtonStyle.DEFAULT,
    "blue": ButtonStyle.PRIMARY,
    "primary": ButtonStyle.PRIMARY,
    "green": ButtonStyle.SUCCESS,
    "success": ButtonStyle.SUCCESS,
    "premium": ButtonStyle.SUCCESS,
    "red": ButtonStyle.DANGER,
    "danger": ButtonStyle.DANGER,
}


def resolve_style(style=None, *, text="", url=False, callback_data=None):
    """Resolve a native style from an explicit name or the button's purpose."""
    if isinstance(style, ButtonStyle):
        return style
    if isinstance(style, str):
        named = _STYLE_NAMES.get(style.strip().casefold())
        if named is not None:
            return named
    if url:
        return ButtonStyle.DEFAULT
    # Callback ids also cover the small-caps labels used by older screens.
    label = f"{text or ''} {callback_data or ''}".translate(_SMALL_CAPS).casefold()
    if "unban" in label:
        return ButtonStyle.SUCCESS
    if any(word in label for word in _DANGER_WORDS):
        return ButtonStyle.DANGER
    if any(word in label for word in _BACK_WORDS):
        return ButtonStyle.DEFAULT
    if any(word in label for word in _SUCCESS_WORDS):
        return ButtonStyle.SUCCESS
    if any(word in label for word in _PRIMARY_WORDS):
        return ButtonStyle.PRIMARY
    return ButtonStyle.DEFAULT


def semantic_style(text, url=False, callback_data=None):
    """Backward-compatible helper for callers that only have a label."""
    return resolve_style(text=text, url=url, callback_data=callback_data)


class Button(PyroButton):
    def __init__(self, text, callback_data=None, url=None, web_app=None,
                 login_url=None, user_id=None, switch_inline_query=None,
                 switch_inline_query_current_chat=None, callback_game=None,
                 requires_password=None, pay=None, copy_text=None,
                 icon_custom_emoji_id=None, style=None, standard_text=None):
        original_text = str(text)
        standard_text = str(standard_text) if standard_text is not None else original_text
        if icon_custom_emoji_id is None:
            # Most AnimeDL screens already use this class directly.  Resolve a
            # leading catalog icon here as well as in ui.btn so older screens
            # get the same premium treatment without callback changes.
            try:
                from .ui import emoji as premium_emoji
                custom, label = premium_emoji.leading(original_text)
            except Exception:
                custom, label = None, original_text
            if custom and label.strip():
                icon_custom_emoji_id = custom
                text = label
        style = resolve_style(style, text=original_text, url=url is not None,
                              callback_data=callback_data)
        super().__init__(text, callback_data=callback_data, url=url, web_app=web_app,
                         login_url=login_url, user_id=user_id, switch_inline_query=switch_inline_query,
                         switch_inline_query_current_chat=switch_inline_query_current_chat,
                         callback_game=callback_game, requires_password=requires_password,
                         pay=pay, copy_text=copy_text, icon_custom_emoji_id=icon_custom_emoji_id,
                         style=style)
        if standard_text != text:
            try:
                self._animedl_standard_text = standard_text
            except Exception:
                pass
