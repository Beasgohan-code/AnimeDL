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
import math as _math
import re as _re

import config
import richgram
from wzgram.enums import ButtonStyle, ParseMode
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
def clamp_percent(percent) -> float:
    """Convert a worker percentage to a finite, bounded float."""
    try:
        if isinstance(percent, str):
            percent = percent.strip().rstrip("%")
        value = float(percent or 0)
    except (TypeError, ValueError):
        return 0.0
    if not _math.isfinite(value):
        return 0.0
    return max(0.0, min(100.0, value))


def bar(percent: float, width: int = 12) -> str:
    """Unicode progress bar (no HTML — safe to use anywhere)."""
    percent = clamp_percent(percent)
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

    Cuts at the last safe boundary and closes the remaining tag stack in
    reverse order.  The stack approach is important for Richgram markup: a
    simple ``<b`` substring check also matches ``<blockquote>`` and can emit
    invalid HTML when a long status is truncated.
    """
    if not html_text or len(html_text) <= limit:
        return html_text

    suffix = "\n<i>… truncated — see the log for full detail</i>"
    if limit <= len(suffix):
        return str(html_text)[:limit]

    # Reserve room for the suffix and a reasonable number of closing tags
    # before cutting.  Pathological tag soup gets a plain-text fallback below.
    budget = max(1, limit - len(suffix) - 64)
    cut = html_text[:budget]

    # Prefer a line boundary in the last ~200 chars.
    nl = cut.rfind("\n", max(0, budget - 200))
    if nl > 0:
        cut = cut[:nl]

    # Do not leave a half-written tag at the end of the cut.
    incomplete = _re.search(r"<\s*/?\s*[A-Za-z][^>]*$", cut)
    if incomplete:
        cut = cut[:incomplete.start()]

    void_tags = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }
    tag_re = _re.compile(
        r"<\s*(/?)\s*([A-Za-z][\w-]*)(?:\s[^>]*)?>", _re.I,
    )
    stack = []
    for match in tag_re.finditer(cut):
        closing = bool(match.group(1))
        tag = match.group(2).lower()
        if tag in void_tags:
            continue
        if not closing:
            if not match.group(0).rstrip().endswith("/>"):
                stack.append(tag)
        elif tag in stack:
            # Valid input closes the most recent matching element.  If the
            # input was malformed, discard the unclosed nested elements too;
            # the plain fallback below handles pathological cases.
            index = len(stack) - 1 - stack[::-1].index(tag)
            del stack[index:]

    closers = "".join(f"</{tag}>" for tag in reversed(stack))
    result = cut + closers + suffix
    if len(result) <= limit:
        return result

    # Too many nested tags can make the closers larger than the budget.  A
    # readable plain-text truncation is safer than slicing markup in half.
    plain = _html.unescape(_re.sub(r"<[^>]*>", "", cut))
    plain = _html.escape(plain, quote=False)
    available = max(0, limit - len(suffix))
    return plain[:available] + suffix if available else suffix[:limit]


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


# Engine names are useful to maintainers and loggers, but they are not useful
# (and often confusing) to people waiting for a file.  Keep this cleanup at the
# presentation boundary: callers can still pass the real engine to the console
# or diagnostic hooks without exposing it in a Telegram card.
_ENGINE_LABELS = (
    (_re.compile(r"N[_-]?m3u8DL(?:-RE)?", _re.I), "download service"),
    (_re.compile(r"yt[-_]dlp|youtube-dl", _re.I), "download service"),
    (_re.compile(r"aria2c|aria2", _re.I), "download service"),
    (_re.compile(r"gallery-dl", _re.I), "media downloader"),
    (_re.compile(r"megadl|libtorrent", _re.I), "download service"),
    (_re.compile(r"ffprobe|ffmpeg", _re.I), "media processor"),
    (_re.compile(r"moviepy", _re.I), "media processor"),
    (_re.compile(r"wzgram|pyrogram|warpcrypto", _re.I), "client runtime"),
    (_re.compile(r"\bpymongo\b", _re.I), "database driver"),
    (_re.compile(r"\bframeworks?\b", _re.I), "runtime"),
    (_re.compile(r"\bengines?\b", _re.I), "service"),
    (_re.compile(r"\bhandlers?\b", _re.I), "component"),
)


def neutralize_engines(value) -> str:
    """Return display text without internal downloader/technology names.

    This deliberately does not touch logging or the engine arguments themselves.
    It is also applied to legacy status fragments so an old worker cannot leak
    a technology name through a new rich card.
    """
    text = str(value or "")
    for pattern, replacement in _ENGINE_LABELS:
        text = pattern.sub(replacement, text)
    return text


def _progress_value(value, limit: int = 160) -> str:
    text = neutralize_engines(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def progress_panel(head_html: str, percentage: float, speed: str, eta: str,
                   done: str, left: str, engine: str = "",
                   sys_html: str = "") -> str:
    """Live download/upload progress layout without engine identities.

    ``engine`` remains in the signature for compatibility with the leech
    workers.  It is intentionally diagnostic-only and is never rendered here.
    """
    percentage = clamp_percent(percentage)
    pct_html = (
        f"<blockquote><code>{bar(percentage, 14)}</code>  "
        f"<b>{percentage:.1f}%</b></blockquote>"
    )
    done_text = _progress_value(done)
    left_text = _progress_value(left)
    done_segments = _re.fullmatch(r"(\d+)\s+seg(?:ments?)?", done_text, _re.I)
    left_segments = _re.fullmatch(r"(\d+)\s+seg(?:ments?)?", left_text, _re.I)
    if done_segments and left_segments:
        size_html = code(f"{done_segments.group(1)} / {left_segments.group(1)} segments")
    else:
        size_html = f"{code(done_text)} / {code(left_text)}"
    rows = kv([
        ("⚡ Speed", code(_progress_value(speed))),
        ("⏳ ETA", code(_progress_value(eta))),
        ("📦 Done / remaining", size_html),
    ])
    safe_head = clamp_html(neutralize_engines(head_html), 700)
    return clamp_html(
        f"{safe_head}{pct_html}{rows}{neutralize_engines(sys_html)}"
    )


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


def notice(title: str, body: str = "", hint: str = "") -> str:
    """Formatted one-off card (heading + note), used for command replies.

    ``body`` and ``hint`` are plain text and are escaped here; pass HTML only
    through the other helpers.
    """
    sections = [note(_html.escape(str(body), quote=False))] if body else []
    if hint:
        sections.append(note(_html.escape(str(hint), quote=False)))
    return clamp_html(panel(title, *sections, level=3))


def error_panel(context: str, err, hint: str = "") -> str:
    # Worker exceptions often contain executable names.  Keep the original
    # exception in logs, but never leak those diagnostics into a user card.
    safe_context = neutralize_engines(context)
    safe_error = neutralize_engines(str(err))
    safe_hint = neutralize_engines(hint)
    body = (
        heading("⚠️ Error", level=3)
        + note(f"{safe_context}")
        + f"<pre>{_html.escape(safe_error)[:2200]}</pre>"
        + (note(safe_hint) if safe_hint else "")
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


def _delivery_markup(markup):
    from animedl.ui import premium_markup
    return premium_markup(markup)


def _prepare_delivery(kwargs: dict) -> dict:
    """Normalize both supported reply-markup keyword spellings."""
    for key in ("reply_markup", "markup"):
        if key in kwargs:
            kwargs[key] = _delivery_markup(kwargs[key])
    return kwargs


def _standard_delivery_kwargs(kwargs: dict):
    """Copy delivery kwargs with any custom button IDs removed."""
    from animedl.ui import standard_markup
    updated = kwargs.copy()
    changed = False
    for key in ("reply_markup", "markup"):
        if key not in updated:
            continue
        standard = standard_markup(updated[key])
        if standard is not updated[key]:
            updated[key] = standard
            changed = True
    return updated if changed else None


async def send(client, chat_id, html_text: str, **kwargs):
    limit = _limit_for(kwargs)
    kwargs = _prepare_delivery(kwargs)
    html = _delivery_html(clamp_html(html_text, limit))
    result = await richgram.rich_send(client, chat_id, html, **kwargs)
    if result is None:
        retry = _standard_delivery_kwargs(kwargs)
        if retry is not None:
            result = await richgram.rich_send(client, chat_id, html, **retry)
    return result


def _limit_for(kwargs) -> int:
    """Telegram allows 4096 chars of text but only 1024 in a caption."""
    return CAPTION_LIMIT if (kwargs.get("caption") or kwargs.get("photo")
                             or kwargs.get("document")) else TEXT_LIMIT


async def reply(message, html_text: str, client=None, quote: bool = True, **kwargs):
    kwargs = _prepare_delivery(kwargs)
    html = _delivery_html(clamp_html(html_text, _limit_for(kwargs)))
    result = await richgram.rich_reply(
        message, html, client=client, quote=quote, **kwargs)
    if result is None:
        retry = _standard_delivery_kwargs(kwargs)
        if retry is not None:
            result = await richgram.rich_reply(
                message, html, client=client, quote=quote, **retry)
    return result


def _is_image_message(target) -> bool:
    """A message that carries media: its visible text is the caption."""
    return any(getattr(target, attr, None) for attr in ("photo", "video", "animation", "document"))


async def _edit_caption(target, html_text: str, reply_markup=None):
    """Edit the caption of a media message, keeping the image.

    Telegram rejects a text edit on a media message, which is why the card lost
    its caption before. Captions are limited to CAPTION_LIMIT characters.
    """
    from wzgram.errors import MessageNotModified
    html = _delivery_html(clamp_html(html_text, CAPTION_LIMIT))
    try:
        return await target.edit_caption(
            caption=html, parse_mode=ParseMode.HTML,
            reply_markup=_delivery_markup(reply_markup),
        )
    except MessageNotModified:
        return target
    except Exception:
        return None


async def edit(target, html_text: str, client=None, **kwargs):
    if _is_image_message(target):
        return await _edit_caption(target, html_text, reply_markup=kwargs.get("reply_markup", kwargs.get("markup")))
    kwargs = _prepare_delivery(kwargs)
    html = _delivery_html(clamp_html(html_text, _limit_for(kwargs)))
    result = await richgram.rich_edit(target, html, client=client, **kwargs)
    if result is None:
        retry = _standard_delivery_kwargs(kwargs)
        if retry is not None:
            result = await richgram.rich_edit(target, html, client=client, **retry)
    return result


async def edit_where(client, chat_id, message_id, html_text: str, **kwargs):
    """Edit a message by (chat_id, message_id) through the rich pipeline.

    richgram's rich_edit reaches the chat_id/message_id keyword branch only
    when *no* client and no message object are supplied. Handing it an explicit
    target keeps the call unambiguous, so it works identically whether or not
    the caller passes a client.
    """
    target = _EditTarget(chat_id, message_id)
    kwargs = _prepare_delivery(kwargs)
    html = _delivery_html(clamp_html(html_text))
    result = await richgram.rich_edit(target, html, client=client, **kwargs)
    if result is None:
        retry = _standard_delivery_kwargs(kwargs)
        if retry is not None:
            result = await richgram.rich_edit(target, html, client=client, **retry)
    return result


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
