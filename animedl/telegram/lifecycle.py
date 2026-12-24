"""Start/stop cards posted to the lifecycle log target.

Telegram's ``send_message`` with ``ParseMode.HTML`` accepts only a small tag
set, so these cards use bold text, ``<code>``, and blockquotes.  Every value is
escaped, and the keep-alive line reflects the real setting instead of a
hard-coded claim.
"""

from __future__ import annotations

import html

from animedl import ui


def _esc(value) -> str:
    return html.escape(str(value if value is not None else "—"), quote=False)


def _keepalive_label(enabled: bool) -> str:
    return "active" if enabled else "off"


def online_text(version, *, keepalive_enabled: bool) -> str:
    return (
        "<blockquote>"
        f"<b>🟢 Bot online</b> · <code>v{_esc(version)}</code>\n"
        "⏱ Uptime clock started\n"
        f"💓 Keep-alive: <b>{_keepalive_label(keepalive_enabled)}</b>"
        "</blockquote>"
    )


def stopped_text(version, uptime_minutes: int) -> str:
    minutes = max(0, int(uptime_minutes or 0))
    return (
        "<blockquote>"
        f"<b>🛑 Bot stopped</b> · <code>v{_esc(version)}</code>\n"
        f"⏱ Uptime: <b>{minutes} min</b>\n"
        "🔄 The host may restart or sleep the service"
        "</blockquote>"
    )


def dashboard_markup(url: str | None):
    """A real URL button for the web dashboard, or ``None`` when unset."""
    if not url:
        return None
    return ui.kb([ui.btn("Dashboard", url=url, icon="📊")])
