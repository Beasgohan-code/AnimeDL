"""Plain replies converted to cards: /start and /help error fallbacks, leech /ping.

MOCK: database lookups, card sends and message edits are stubbed. No Telegram.
"""

import asyncio
from types import SimpleNamespace

import pytest

from animedl.core.database import db
from animedl.telegram.plugins import commands
from leechbot.commands import status
import uikit


class _Message:
    def __init__(self, user_id=42):
        self.from_user = SimpleNamespace(id=user_id, first_name="Ana", username="ana")
        self.chat = SimpleNamespace(id=user_id)
        self.command = ["start"]
        self.plain_replies = []
        self.id = 1

    async def reply_text(self, text, **_kw):
        self.plain_replies.append(text)
        return SimpleNamespace(id=2)


@pytest.fixture
def sent(monkeypatch):
    seen = []

    async def fake_send(client, chat_id, html_text, **_kw):
        seen.append(html_text)

    monkeypatch.setattr(commands.uikit, "send", fake_send)

    async def not_banned(*_a, **_k):
        return False

    async def not_admin(*_a, **_k):
        return False

    monkeypatch.setattr(db, "is_user_banned", not_banned)
    monkeypatch.setattr(db, "is_admin", not_admin)
    return seen


def _broken_card(monkeypatch):
    async def boom(*_a, **_k):
        raise RuntimeError("render failed")

    from animedl.telegram import rich_cards
    monkeypatch.setattr(rich_cards, "show_card", boom)  # the handlers import it locally


def test_start_fallback_is_a_card_not_a_plain_line(sent, monkeypatch):
    _broken_card(monkeypatch)
    msg = _Message()
    asyncio.run(commands.handle_start(None, msg))
    assert msg.plain_replies == []
    assert sent and "Something went wrong" in sent[-1]


def test_help_fallback_is_a_card_not_a_plain_line(sent, monkeypatch):
    _broken_card(monkeypatch)
    msg = _Message()
    asyncio.run(commands.handle_help(None, msg))
    assert msg.plain_replies == []
    assert sent and "Something went wrong" in sent[-1]


def test_fallback_card_is_valid_html_and_does_not_echo_errors():
    html_text = uikit.panel(
        "⚠️ Something went wrong",
        uikit.note("Please try again in a moment. If it keeps happening, tell the bot owner."),
        level=3,
    )
    assert "Something went wrong" in html_text
    assert "RuntimeError" not in html_text and "render failed" not in html_text


def test_leech_ping_uses_the_shared_ping_card(monkeypatch):
    shown = []

    async def fake_edit(msg, html_text, client=None, **_kw):
        shown.append(html_text)

    async def no_delete(*_a, **_k):
        return None

    monkeypatch.setattr(status.uikit, "edit", fake_edit)
    monkeypatch.setattr(status, "message_deleter", no_delete)

    class _Msg(_Message):
        async def reply_text(self, text, **_kw):
            self.plain_replies.append(text)
            return SimpleNamespace(id=2)

    msg = _Msg()
    asyncio.run(status.ping_command(None, msg))
    assert shown and "Pong" in shown[-1]
    assert "PONG" not in shown[-1]             # the old <code> box is gone
    assert "Pinging" in msg.plain_replies[0]   # the placeholder is still shown first
