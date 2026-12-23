# ============================================================================
#  AnimeDL — UI Kit (rich formatting layer)
# ============================================================================
#  Modern message design system built on `richgram` (by Badmunda05), which
#  renders Telegram Bot API 10.3 rich messages — native headings, tables,
#  expandable sections and styled buttons — with an automatic plain-HTML
#  fallback whenever a client or delivery path can't do rich.
#
#  RULES for using this module:
#    • Text containing rich-only tags (<h1-6>, <table>, <details>,
#      <tg-button>, …) MUST be delivered through uikit.send / uikit.edit /
#      uikit.reply — never through raw edit_text / reply_text.
#    • Classic-safe tags (<b>, <i>, <code>, <blockquote>, <a>, <pre>) may go
#      anywhere, as before.
# ============================================================================

import html as _html

import config
import richgram
from wzgram.enums import ButtonStyle
from animedl.button import resolve_style
from richgram import (
    RICH_AVAILABLE,
    rich_heading,
    rich_kv_table,
    rich_details,
    rich_note,
    rich_footer,
    rich_button,
    rich_button_row,
    rich_esc,
)

# Re-export for callers
RICH = RICH_AVAILABLE
esc = rich_esc

# Telegram rejects text over 4096 chars *after* entity parsing; leave headroom
# for the rich→HTML fallback which can expand the markup.
CAPTION_LIMIT = 1024
TEXT_LIMIT = 3900

BAR_FILL = "▰"
BAR_EMPTY = "▱"
BRAND = "AnimeDL"


# ---------------------------------------------------------------------------
# Primitives
# ---------------------------------------------------------------------------
def bar(percent: float, width: int = 12) -> str:
    """Unicode progress bar (no HTML — safe to use anywhere)."""
    percent = max(0.0, min(100.0, float(percent)))
    filled = round(width * percent / 100)
    return BAR_FILL * filled + BAR_EMPTY * (width - filled)


def heading(text: str, level: int = 2) -> str:
    return rich_heading(text, level=level)


def kv(pairs) -> str:
    """Key/value table from an iterable of (label, value) pairs."""
    return rich_kv_table([(k, v) for k, v in pairs])


def details(summary: str, body: str, open: bool = False) -> str:
    return rich_details(summary, body, open=open)


def note(text: str, expandable: bool = False) -> str:
    return rich_note(text, expandable=expandable)


def footer(extra: str = "") -> str:
    tail = f" • {extra}" if extra else ""
    return rich_footer(f"{BRAND} v{config.VERSION}{tail}")


def clamp_html(html_text: str, limit: int = TEXT_LIMIT) -> str:
    """Keep a rendered card inside Telegram's limit without breaking markup.

    Cuts at the last safe boundary and re-closes any tag we sliced through, so
    a giant traceback shows its head instead of the send failing outright.
    """
    if not html_text or len(html_text) <= limit:
        return html_text

    suffix = "\n<i>… truncated — see the log for full detail</i>"
    # Reserve room for the closing tags and the suffix *before* cutting. The
    # old version cut at `limit` and then appended closers + suffix on top,
    # which pushed the result past the limit it was asked to respect — and
    # Telegram rejects an over-long card outright, so the "safe" path failed.
    budget = max(1, limit - len(suffix) - 64)
    cut = html_text[:budget]

    # prefer a line boundary in the last ~200 chars
    nl = cut.rfind("\n", max(0, budget - 200))
    if nl > 0:
        cut = cut[:nl]

    # balance the tags we cut through (never reopen, only close)
    closers = ""
    for tag in ("pre", "code", "blockquote", "b", "i", "s", "u", "a",
                "tg-collapsible"):
        opens = cut.count(f"<{tag}")
        closes = cut.count(f"</{tag}>")
        if opens > closes:
            closers += f"</{tag}>" * (opens - closes)

    result = cut + closers + suffix
    # Absolute guarantee, even for pathological tag soup: the caller relies on
    # this to avoid a rejected send.
    return result[:limit] if len(result) > limit else result


def code(value) -> str:
    return f"<code>{_html.escape(str(value), quote=False)}</code>"


def bold(value) -> str:
    return f"<b>{_html.escape(str(value), quote=False)}</b>"


# ---------------------------------------------------------------------------
# Buttons
# ---------------------------------------------------------------------------
_RICH_STYLE_NAMES = {
    "default": "default", "neutral": "default", "secondary": "default",
    "primary": "primary", "blue": "primary", "success": "success",
    "green": "success", "premium": "success", "danger": "danger",
    "red": "danger", "link": "link",
}
_NATIVE_STYLE_NAMES = {
    ButtonStyle.DEFAULT: "default", ButtonStyle.PRIMARY: "primary",
    ButtonStyle.SUCCESS: "success", ButtonStyle.DANGER: "danger",
}


def btn(label: str, callback_data: str = None, url: str = None,
        style: str = None) -> str:
    """One styled button fragment with the shared semantic colour palette."""
    if style is None:
        native = resolve_style(text=label, url=url is not None,
                               callback_data=callback_data)
        style = _NATIVE_STYLE_NAMES.get(native, "default")
    else:
        style = _RICH_STYLE_NAMES.get(str(style).casefold(), str(style))
    if callback_data is not None:
        return rich_button(label, callback_data=callback_data, style=style)
    return rich_button(label, url=url, style=style)


def btn_row(*buttons_) -> str:
    return rich_button_row(*buttons_)


def buttons(*rows) -> str:
    """Full button block from rows of btn() fragments."""
    return "".join(rich_button_row(*row) for row in rows)


# ---------------------------------------------------------------------------
# Panels
# ---------------------------------------------------------------------------
def panel(title: str, *sections, level: int = 2, with_footer: bool = True) -> str:
    """Heading + sections + brand footer."""
    parts = [heading(title, level=level)]
    parts.extend(s for s in sections if s)
    if with_footer:
        parts.append(footer())
    return "".join(parts)


def progress_panel(head_html: str, percentage: float, speed: str, eta: str,
                   done: str, left: str, engine: str,
                   sys_html: str = "") -> str:
    """Live download/upload progress layout."""
    pct_html = (
        f"<blockquote><code>{bar(percentage, 14)}</code>  "
        f"<b>{percentage:.1f}%</b></blockquote>"
    )
    rows = kv([
        ("⚡ Speed", code(speed)),
        ("⏳ ETA", code(eta)),
        ("📦 Size", f"{code(done)} / {code(left)}"),
        ("🔧 Engine", code(engine)),
    ])
    return f"{head_html}{pct_html}{rows}{sys_html}"


def ping_panel(latency_ms: float, uptime: str, quality: str, sys_pairs) -> str:
    body = (
        heading("🏓 Pong!", level=3)
        + f"<blockquote>{code(f'{latency_ms:.2f} ms')} · {bold(quality)}</blockquote>"
        + kv([("⏱️ Uptime", code(uptime)), ("🤖 Version", code(f"v{config.VERSION}"))])
        + kv(list(sys_pairs))
    )
    return panel("Latency", body, level=3)


def status_panel(active_html: str, queue_html: str) -> str:
    return panel("📡 Task Status", active_html, queue_html, level=3)


def queue_panel(items_html: str, total: int) -> str:
    body = heading("📋 Download Queue", level=3) + items_html
    if total:
        body += note(f"Total queued: {total}")
    return panel("Queue", body, level=3)


def stats_panel(bot_pairs, storage_html: str, sys_pairs, specs_pairs) -> str:
    body = (
        heading("📊 Statistics", level=3)
        + kv(list(bot_pairs))
        + storage_html
        + details("🖥️ System", kv(list(sys_pairs)))
        + details("⚙️ Specs", kv(list(specs_pairs)))
    )
    return panel("AnimeDL", body, level=3)


def summary_panel(summary_pairs, extra_html: str = "") -> str:
    body = heading("✅ Task Complete", level=3) + kv(list(summary_pairs)) + extra_html
    return panel("Done", body, level=3)


def error_panel(context: str, err, hint: str = "") -> str:
    body = (
        heading("⚠️ Error", level=3)
        + note(f"{context}")
        + f"<pre>{_html.escape(str(err))[:2200]}</pre>"
        + (note(hint) if hint else "")
    )
    return clamp_html(panel("Something went wrong", body, level=3))


# ---------------------------------------------------------------------------
# Delivery (rich with automatic fallback — the ONLY sanctioned way to send
# text that contains rich-only tags)
# ---------------------------------------------------------------------------
def _delivery_html(html_text: str) -> str:
    """Apply the shared premium-emoji hook at the delivery boundary."""
    from animedl.ui import premium
    return premium(html_text)


async def send(client, chat_id, html_text: str, **kwargs):
    limit = _limit_for(kwargs)
    return await richgram.rich_send(
        client, chat_id, _delivery_html(clamp_html(html_text, limit)), **kwargs
    )


def _limit_for(kwargs) -> int:
    """Telegram allows 4096 chars of text but only 1024 in a caption."""
    return CAPTION_LIMIT if (kwargs.get("caption") or kwargs.get("photo")
                             or kwargs.get("document")) else TEXT_LIMIT


async def reply(message, html_text: str, client=None, quote: bool = True, **kwargs):
    return await richgram.rich_reply(
        message, _delivery_html(clamp_html(html_text, _limit_for(kwargs))),
        client=client, quote=quote, **kwargs)


async def edit(target, html_text: str, client=None, **kwargs):
    return await richgram.rich_edit(
        target, _delivery_html(clamp_html(html_text, _limit_for(kwargs))),
        client=client, **kwargs)


async def edit_where(client, chat_id, message_id, html_text: str, **kwargs):
    """Edit a message by (chat_id, message_id) through the rich pipeline.

    richgram's rich_edit reaches the chat_id/message_id keyword branch only
    when *no* client and no message object are supplied. Handing it an explicit
    target keeps the call unambiguous, so it works identically whether or not
    the caller passes a client.
    """
    target = _EditTarget(chat_id, message_id)
    return await richgram.rich_edit(
        target, _delivery_html(clamp_html(html_text)), client=client, **kwargs
    )


class _EditTarget:
    """Minimal stand-in exposing .chat.id / .id for rich_edit."""
    __slots__ = ("chat", "id")

    def __init__(self, chat_id, message_id):
        self.chat = _ChatRef(chat_id)
        self.id = message_id


class _ChatRef:
    __slots__ = ("id",)

    def __init__(self, chat_id):
        self.id = chat_id
