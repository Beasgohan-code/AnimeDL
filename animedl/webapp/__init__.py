"""Telegram Mini App: sign-in, the all-users page and the web app shell."""

import os


def webapp_url() -> str:
    """Public https URL of the Mini App, or "" when no public address is known.

    Telegram only accepts https URLs for web_app buttons, so anything else is
    treated as "not configured" and the bot simply omits the button.
    """
    base = (os.getenv("WEB_APP_URL") or os.getenv("WEB_URL")
            or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if not base:
        return ""
    if not base.startswith("https://"):
        if base.startswith("http://"):
            return ""
        base = "https://" + base
    return base + "/app"
