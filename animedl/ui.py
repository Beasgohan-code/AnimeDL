"""Premium Richgram UI helpers with a safe classic-HTML fallback."""
from __future__ import annotations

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
    def __init__(self):
        path = Path(config.ROOT) / "assets" / "emoji.json"
        self.stock = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.ids = {key.replace("\ufe0f", ""): str(value) for key, value in self.stock.items()}
        keys = sorted(self.ids, key=len, reverse=True)
        self.pattern = re.compile(
            "|".join("\\ufe0f?".join(re.escape(char) for char in key) + "\\ufe0f?" for key in keys)
        ) if keys else None
        self.on = bool(getattr(config, "PREMIUM_EMOJI", True))

    def id(self, char: str) -> str | None:
        return self.ids.get(char.replace("\ufe0f", "")) if self.on else None

    def set_enabled(self, enabled: bool) -> None:
        self.on = bool(enabled and getattr(config, "PREMIUM_EMOJI", True))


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
        if not found:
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
    return Button(label, callback_data=data, url=url, icon_custom_emoji_id=custom,
                  style=style)


def kb(*lines: Iterable):
    grid = [[button for button in line if button] for line in lines if line]
    grid = [line for line in grid if line]
    return InlineKeyboardMarkup(grid) if grid else None


def rows(buttons: Sequence, per_row: int) -> list[list]:
    return [list(buttons[index:index + per_row]) for index in range(0, len(buttons), per_row)]


async def send(bot, chat: int, html: str, markup=None, picture=None, reply_to: int | None = None):
    """Send a rich message, falling back to a normal HTML message/photo."""
    if picture:
        try:
            return await bot.send_photo(chat, photo=picture, caption=rich_caption(premium(html)),
                                        parse_mode=ParseMode.HTML, reply_markup=markup,
                                        reply_to_message_id=reply_to)
        except Exception as exc:
            log.debug("photo UI fallback failed: %r", exc)
    sent = await rich_send(bot, chat, premium(html), reply_markup=markup,
                           reply_to_message_id=reply_to)
    if sent is not None:
        return sent
    return await bot.send_message(chat, rich_caption(premium(html)), parse_mode=ParseMode.HTML,
                                  reply_markup=markup, reply_to_message_id=reply_to)


async def edit(bot, message, html: str, markup=None):
    if message is None:
        return None
    done = await rich_edit(message, premium(html), client=bot, reply_markup=markup)
    if done is not None:
        return done
    try:
        return await bot.edit_message_text(message.chat.id, message.id, rich_caption(premium(html)),
                                           parse_mode=ParseMode.HTML, reply_markup=markup)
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
