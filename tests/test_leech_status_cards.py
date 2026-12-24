"""Leech /status, /queue and the shared Queue.list_items summary as escaped cards.

MOCK: uikit.reply / uikit.edit are recorders; message_deleter is a no-op.
Regression: queued names and the active status line went into HTML unescaped,
so a '<' or '&' in a link or file name broke the card.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import status
from leechbot.utility import variables


@pytest.fixture
def shown(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return SimpleNamespace(delete=lambda: None)

    async def no_delete(user_msg, bot_msg):
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(status, "message_deleter", no_delete)
    return captured


def _owner_msg():
    return SimpleNamespace(text="/status", command=["status"],
                           chat=SimpleNamespace(id=OWNER),
                           from_user=SimpleNamespace(id=OWNER))


def _fresh_queue():
    return type(variables.Queue)()


def test_status_idle_shows_no_task_and_empty_queue(shown, monkeypatch):
    monkeypatch.setattr(variables.BOT.State, "task_going", False)
    monkeypatch.setattr(status, "Queue", _fresh_queue())
    asyncio.run(status.status_command(None, _owner_msg()))
    html = shown[-1]
    assert "No task running" in html
    assert "Queue is empty" in html
    assert "<pre>" not in html


def test_queue_items_escape_names(monkeypatch):
    q = _fresh_queue()
    q._queue.append({"links": ["https://x/a?b=1&c=2"], "name": "Show <b>x</b> & y",
                     "mode": "leech"})
    lines = q.list_items()
    assert len(lines) == 1
    assert "Show &lt;b&gt;x&lt;/b&gt; &amp; y" in lines[0]
    assert "<b>x</b>" not in lines[0]


def test_status_queue_with_special_characters_is_escaped(shown, monkeypatch):
    monkeypatch.setattr(variables.BOT.State, "task_going", False)
    q = _fresh_queue()
    q._queue.append({"links": ["https://x/a?b=1&c=<2>"], "name": "Name <i>&</i>",
                     "mode": "leech"})
    q._current = {"links": ["https://y/z?q=<3>&r=4"], "name": "Now <u>", "mode": "leech"}
    monkeypatch.setattr(status, "Queue", q)
    asyncio.run(status.status_command(None, _owner_msg()))
    html = shown[-1]
    assert "Name &lt;i&gt;&amp;&lt;/i&gt;" in html
    assert "https://y/z?q=&lt;3&gt;&amp;r=4" in html
    assert "<i>&</i>" not in html


def test_status_active_head_is_escaped(shown, monkeypatch):
    monkeypatch.setattr(variables.BOT.State, "task_going", True)
    # Tag-like text is stripped before display; a bare '&' and '<' must still be escaped.
    monkeypatch.setattr(variables.Messages, "status_head", "Fetching a & b < c", raising=False)
    monkeypatch.setattr(status, "Queue", _fresh_queue())
    asyncio.run(status.status_command(None, _owner_msg()))
    html = shown[-1]
    assert "Fetching a &amp; b &lt; c" in html
