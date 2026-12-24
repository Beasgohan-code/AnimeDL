"""Premium Richgram UI helpers with a safe classic-HTML fallback."""
from __future__ import annotations

import copy
import json
import logging
import re
from pathlib import Path
from typing import Iterable, Sequence

from wzgram.enums import ParseMode
from wzgram.types import InlineKeyboardMarkup

import config
from richgram import (
    add_html_hook, rich_caption, rich_details, rich_edit, rich_footer,
    rich_heading, rich_note, rich_send, rich_table,
)
from .button import Button, resolve_style

log = logging.getLogger(__name__)


class Emoji:
    """Load an explicitly supplied Telegram custom emoji catalog.

    Standard Unicode emoji are the default.  A custom JSON object can be
    supplied without a code change; invalid files or entries are ignored so a
    presentation option can never prevent the Telegram bot from starting.
    """

    def __init__(self, path=None, custom_path=None):
        # The stock file is a reference catalog, not proof that these numeric
        # IDs belong to this bot.  Only an explicitly supplied path opts into
        # them; the normal installation keeps safe Unicode emoji.
        explicit_path = path is not None
        self.path = self._resolve(
            path if explicit_path else Path(config.ROOT) / "assets" / "emoji.json"
        )
        if custom_path is None:
            custom_path = getattr(config, "PREMIUM_EMOJI_FILE", "")
        if not custom_path:
            candidate = Path(config.ROOT) / "assets" / "emoji.custom.json"
            custom_path = candidate if candidate.exists() else ""
        self.custom_path = self._resolve(custom_path) if custom_path else None
        self.stock = self._load(self.path)
        self.custom = self._load(self.custom_path)
        self.ids = {}
        if explicit_path:
            self.ids.update({
                key.replace("\ufe0f", ""): str(value)
                for key, value in self.stock.items()
            })
        self.ids.update({
            key.replace("\ufe0f", ""): str(value)
            for key, value in self.custom.items()
        })
        self._display = {}
        for catalog in (self.stock, self.custom):
            for char, value in catalog.items():
                emoji_id = str(value).strip()
                if (
                    emoji_id.isdigit()
                    and self.ids.get(char.replace("\ufe0f", "")) == emoji_id
                ):
                    self._display[emoji_id] = char
        keys = sorted(self.ids, key=len, reverse=True)
        self.pattern = re.compile(
            "|".join("\\ufe0f?".join(re.escape(char) for char in key) + "\\ufe0f?" for key in keys)
        ) if keys else None
        self.on = bool(getattr(config, "PREMIUM_EMOJI", True) and self.ids)

    @staticmethod
    def _resolve(path) -> Path:
        candidate = Path(path)
        return candidate if candidate.is_absolute() else Path(config.ROOT) / candidate

    @staticmethod
    def _load(path) -> dict:
        if not path or not path.exists():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            # Also accept the common {"emojis": {...}} wrapper.
            if isinstance(payload, dict) and isinstance(payload.get("emojis"), dict):
                payload = payload["emojis"]
            if not isinstance(payload, dict):
                raise ValueError("expected a JSON object")
            result = {}
            for char, value in payload.items():
                emoji_id = str(value).strip() if value is not None else ""
                if not isinstance(char, str) or not char or not emoji_id.isdigit():
                    log.warning("Ignoring invalid custom emoji entry in %s", path)
                    continue
                result[char] = emoji_id
            return result
        except (OSError, TypeError, ValueError) as exc:
            log.warning("Could not load emoji catalog %s: %s", path, exc)
            return {}

    def id(self, char: str) -> str | None:
        return self.ids.get(char.replace("\ufe0f", "")) if self.on else None

    @staticmethod
    def _sequence_continues(value: str, end: int) -> bool:
        """Whether a match ends inside a multi-codepoint emoji sequence."""
        while end < len(value) and value[end] == "\ufe0f":
            end += 1
        if end >= len(value):
            return False
        char = value[end]
        return (
            char in ("\u200d", "\u20e3")
            or "\U0001f3fb" <= char <= "\U0001f3ff"  # skin tones
            or "\U0001f1e6" <= char <= "\U0001f1ff"  # regional indicators
            or "\U000e0020" <= char <= "\U000e007f"  # emoji tag sequences
        )

    def leading(self, text: str) -> tuple[str | None, str]:
        """Return a custom ID and label when *text* starts with a known icon."""
        value = str(text or "")
        if not self.on or not self.pattern:
            return None, value
        match = self.pattern.match(value)
        if not match or self._sequence_continues(value, match.end()):
            return None, value
        found = self.ids.get(match.group(0).replace("\ufe0f", ""))
        if not found:
            return None, value
        remainder = value[match.end():]
        if remainder.startswith("\ufe0f"):
            remainder = remainder[1:]
        return found, remainder.lstrip()

    def standard_label(self, text: str, custom_id) -> str:
        """Restore a Unicode label when a custom button is rejected."""
        value = str(custom_id or "")
        char = self._display.get(value)
        if not char:
            return str(text or "")
        label = str(text or "")
        if label.startswith(char) or label.startswith(char.replace("\ufe0f", "")):
            return label
        return f"{char} {label}".strip()

    def set_enabled(self, enabled: bool) -> None:
        self.on = bool(
            enabled and getattr(config, "PREMIUM_EMOJI", True) and self.ids
        )


emoji = Emoji()
# Keep existing custom-emoji tags and verbatim blocks intact. Richgram applies
# HTML hooks during normalization as well as during sending, so this hook must
# be idempotent rather than wrapping an emoji twice.
_KEEP = re.compile(
    r"(<tg-emoji\b[^>]*>.*?</tg-emoji>|<code\b.*?</code>|<pre\b.*?</pre>|<[^>]+>)",
    re.I | re.S,
)


@add_html_hook
def premium(html: str) -> str:
    """Replace plain emoji with Telegram custom emoji outside HTML tags."""
    if not emoji.on or not emoji.pattern:
        return html
    remaining = 90

    def swap(match):
        nonlocal remaining
        if remaining <= 0:
            return match.group(0)
        found = emoji.ids.get(match.group(0).replace("\ufe0f", ""))
        if not found or emoji._sequence_continues(match.string, match.end()):
            return match.group(0)
        remaining -= 1
        return f'<tg-emoji emoji-id="{found}">{match.group(0)}</tg-emoji>'

    output, last = [], 0
    for found in _KEEP.finditer(html):
        output.append(emoji.pattern.sub(swap, html[last:found.start()]))
        output.append(found.group(0))
        last = found.end()
    output.append(emoji.pattern.sub(swap, html[last:]))
    return "".join(output)


def premium_markup(markup):
    """Apply premium leading icons to native inline keyboards.

    Some legacy screens still instantiate ``wzgram`` buttons directly instead
    of using :func:`btn`.  Normalize those at the delivery boundary without
    mutating the caller's keyboard.  Buttons which already have an explicit
    icon, or whose icon is not in the catalog, are left exactly as they are.
    """
    if markup is None or not emoji.on or not emoji.pattern:
        return markup
    rows = getattr(markup, "inline_keyboard", None)
    if rows is None:
        return markup
    changed = False
    normalized = []
    for row in rows:
        new_row = []
        for button in row:
            text = getattr(button, "text", "")
            if getattr(button, "icon_custom_emoji_id", None) is None and text:
                found, label = emoji.leading(text)
                if found and label.strip():
                    original = button
                    try:
                        button = copy.copy(original)
                        button._animedl_standard_text = text
                        button.text = label
                        button.icon_custom_emoji_id = found
                        changed = True
                    except Exception as exc:
                        log.debug("Could not normalize button icon: %r", exc)
                        button = original
            new_row.append(button)
        normalized.append(new_row)
    if not changed:
        return markup
    try:
        return InlineKeyboardMarkup(
            normalized, force_reply=getattr(markup, "force_reply", None)
        )
    except Exception as exc:
        log.debug("Could not rebuild inline keyboard: %r", exc)
        return markup


def standard_markup(markup):
    """Return a Unicode-only keyboard for safe Telegram fallback delivery."""
    if markup is None:
        return None
    rows = getattr(markup, "inline_keyboard", None)
    if rows is None:
        return markup
    changed = False
    normalized = []
    for row in rows:
        new_row = []
        for button in row:
            custom_id = getattr(button, "icon_custom_emoji_id", None)
            if custom_id is None:
                new_row.append(button)
                continue
            original = button
            try:
                button = copy.copy(original)
                standard_text = getattr(original, "_animedl_standard_text", None)
                button.text = (
                    standard_text if standard_text is not None
                    else emoji.standard_label(button.text, custom_id)
                )
                button.icon_custom_emoji_id = None
                changed = True
            except Exception as exc:
                log.debug("Could not restore standard button icon: %r", exc)
                button = original
            new_row.append(button)
        normalized.append(new_row)
    if not changed:
        return markup
    try:
        return InlineKeyboardMarkup(
            normalized, force_reply=getattr(markup, "force_reply", None)
        )
    except Exception as exc:
        log.debug("Could not rebuild standard keyboard: %r", exc)
        return markup


def head(text: str, level: int = 3) -> str:
    return rich_heading(text, level)


def note(text: str, folded: bool = False) -> str:
    return rich_note(text, folded)


def table(headers: Sequence | None, rows: Iterable[Sequence]) -> str:
    return rich_table(headers, rows).replace('<table border="1">', "<table bordered striped>", 1)


def kv(pairs: Iterable) -> str:
    return table(None, [(f"<b>{name}</b>", value) for name, value in pairs if value is not None])


def foot(text: str) -> str:
    return rich_footer(text)


def details(title: str, body: str, opened: bool = False) -> str:
    return rich_details(title, body, opened)


def bar(done: float, total: float, size: int = 12) -> str:
    share = 0 if not total else max(0.0, min(1.0, done / total))
    full = round(share * size)
    return "▰" * full + "▱" * (size - full) + f" {share * 100:.0f}%"


def btn(text: str, data: str | None = None, icon: str = "", color: str | None = None,
        url: str | None = None):
    """Build a button with the same semantic palette as classic keyboards.

    ``color`` accepts the old blue/green/red names as well as Telegram's
    primary/success/danger names and the premium alias (green).
    """
    custom = emoji.id(icon) if icon else None
    label = text if custom else (f"{icon} {text}".strip() if icon else text)
    if data and len(data.encode()) > 64:
        raise ValueError("callback data exceeds Telegram's 64-byte limit")
    style = resolve_style(color, text=label, url=url is not None,
                          callback_data=data)
    standard_text = f"{icon} {text}".strip() if icon else label
    return Button(label, callback_data=data, url=url, icon_custom_emoji_id=custom,
                  style=style, standard_text=standard_text)


def kb(*lines: Iterable):
    grid = [[button for button in line if button] for line in lines if line]
    grid = [line for line in grid if line]
    return InlineKeyboardMarkup(grid) if grid else None


def rows(buttons: Sequence, per_row: int) -> list[list]:
    return [list(buttons[index:index + per_row]) for index in range(0, len(buttons), per_row)]


async def send(bot, chat: int, html: str, markup=None, picture=None, reply_to: int | None = None):
    """Send a rich message, falling back to a normal HTML message/photo."""
    markup = premium_markup(markup)
    standard = standard_markup(markup)
    if picture:
        try:
            return await bot.send_photo(chat, photo=picture, caption=rich_caption(premium(html)),
                                        parse_mode=ParseMode.HTML, reply_markup=markup,
                                        reply_to_message_id=reply_to)
        except Exception as exc:
            log.debug("photo UI fallback failed: %r", exc)
            if standard is not markup:
                try:
                    return await bot.send_photo(
                        chat, photo=picture, caption=rich_caption(premium(html)),
                        parse_mode=ParseMode.HTML, reply_markup=standard,
                        reply_to_message_id=reply_to,
                    )
                except Exception as retry_exc:
                    log.debug("standard photo UI fallback failed: %r", retry_exc)
    sent = await rich_send(bot, chat, premium(html), reply_markup=markup,
                           reply_to_message_id=reply_to)
    if sent is None and standard is not markup:
        sent = await rich_send(bot, chat, premium(html), reply_markup=standard,
                               reply_to_message_id=reply_to)
    if sent is not None:
        return sent
    return await bot.send_message(chat, rich_caption(premium(html)), parse_mode=ParseMode.HTML,
                                  reply_markup=standard, reply_to_message_id=reply_to)


async def edit(bot, message, html: str, markup=None):
    if message is None:
        return None
    markup = premium_markup(markup)
    standard = standard_markup(markup)
    done = await rich_edit(message, premium(html), client=bot, reply_markup=markup)
    if done is not None:
        return done
    if standard is not markup:
        done = await rich_edit(message, premium(html), client=bot, reply_markup=standard)
        if done is not None:
            return done
    try:
        return await bot.edit_message_text(message.chat.id, message.id, rich_caption(premium(html)),
                                           parse_mode=ParseMode.HTML, reply_markup=standard)
    except Exception as exc:
        log.debug("rich edit fallback failed: %r", exc)
        # Never report a failed edit as a successful update.  Callers can then
        # choose a replacement-card or another safe fallback.
        return None


async def show(bot, target, html: str, markup=None, picture=None):
    if hasattr(target, "data") and getattr(target, "message", None) is not None:
        message = target.message
        try:
            done = await edit(bot, message, html, markup)
            if done is not None:
                return done
        except Exception:
            pass
        # A photo caption cannot become a rich text message in place.  Replace
        # it only after a new card has been delivered successfully.
        is_photo = bool(getattr(message, "photo", None) or getattr(message, "caption", None))
        if not is_photo:
            return None
        sent = await send(bot, message.chat.id, html, markup, picture)
        if sent is not None:
            try:
                await message.delete()
            except Exception:
                pass
        return sent
    if hasattr(target, "data"):
        return await send(bot, target.from_user.id, html, markup, picture)
    return await send(bot, target.chat.id, html, markup, picture)


async def toast(query, text: str = "", alert: bool = False) -> None:
    try:
        await query.answer(text[:200] or None, show_alert=alert)
    except Exception:
        pass
