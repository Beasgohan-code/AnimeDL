"""Leech /autorename and /speed cards.

MOCK: uikit.reply / uikit.edit are recorders; no Telegram calls.
Regression: the saved template was echoed into HTML unescaped.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import autorename, settings
from leechbot.utility.variables import BOT


class _Sent:
    def __init__(self, html):
        self.html = html

    async def delete(self):
        return None


@pytest.fixture
def sent(monkeypatch):
    captured = []
    markups = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        markups.append(kwargs.get("reply_markup"))
        return _Sent(html_text)

    async def no_delete(user_msg, bot_msg):
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(autorename, "message_deleter", no_delete)
    return captured, markups


def _msg(text, owner=True):
    return SimpleNamespace(
        text=text, command=text.split(), chat=SimpleNamespace(id=OWNER if owner else 999),
        from_user=SimpleNamespace(id=OWNER if owner else 999),
    )


def test_autorename_saved_template_is_escaped(sent, monkeypatch):
    captured, _ = sent
    monkeypatch.setattr(BOT.Setting, "autorename_template", "", raising=False)
    asyncio.run(autorename.autorename_command(None, _msg("/autorename [S{season}] <b>x</b> & y")))
    html = captured[-1]
    assert "Template Saved" in html
    assert "&lt;b&gt;x&lt;/b&gt; &amp; y" in html
    assert "<b>x</b>" not in html


def test_autorename_clear(sent, monkeypatch):
    captured, _ = sent
    asyncio.run(autorename.autorename_command(None, _msg("/autorename clear")))
    assert "Template Cleared" in captured[-1]


def test_autorename_usage_shows_current_and_examples(sent, monkeypatch):
    captured, _ = sent
    monkeypatch.setattr(BOT.Setting, "autorename_template", "Show {episode}", raising=False)
    asyncio.run(autorename.autorename_command(None, _msg("/autorename")))
    assert "Auto-Rename Template" in captured[-1]
    assert "Show {episode}" in captured[-1]
    assert "{season}" in captured[-1]


def test_speed_card_keeps_callbacks(sent, monkeypatch):
    captured, markups = sent
    monkeypatch.setattr(settings.config, "BANDWIDTH_LIMIT", "", raising=False)
    asyncio.run(settings.speed_command(None, _msg("/speed")))
    assert "Bandwidth Limit" in captured[-1]
    assert "Unlimited" in captured[-1]
    data = [b.callback_data for row in markups[-1].inline_keyboard for b in row]
    for expected in ("spd-", "spd-50M", "spd-20M", "spd-10M", "spd-5M", "spd-1M", "back"):
        assert expected in data
