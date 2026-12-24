"""Leech /rss_* commands.

MOCK: uikit.reply / uikit.edit are recorders; the RSS store is patched.
Regression: feed URLs and error text used to go into HTML unescaped.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import rss


class _Sent:
    def __init__(self, html):
        self.html = html

    async def delete(self):
        return None


@pytest.fixture
def sent(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return _Sent(html_text)

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    async def no_delete(user_msg, bot_msg):
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    monkeypatch.setattr(rss, "message_deleter", no_delete)
    return captured


def _msg(text, owner=True):
    return SimpleNamespace(
        text=text, command=text.split(),
        chat=SimpleNamespace(id=OWNER if owner else 999),
        from_user=SimpleNamespace(id=OWNER if owner else 999),
    )


def _run(handler, text, owner=True):
    return asyncio.run(handler(None, _msg(text, owner)))


def test_rss_add_without_arguments_shows_usage_and_real_commands(sent):
    _run(rss.rss_add_command, "/rss_add")
    assert "Add an RSS Feed" in sent[-1]
    assert "ytupload" in sent[-1]          # from FEED_COMMANDS, the source of truth
    assert "tupload" in sent[-1]
    assert "&lt;rss_url&gt;" in sent[-1]     # shown to the user as <rss_url>


def test_rss_add_success_escapes_url(sent, monkeypatch):
    monkeypatch.setattr(rss, "add_feed", lambda url, command, interval: 7)
    _run(rss.rss_add_command, "/rss_add https://e.com/f?a=1&b=<x> ytupload 30")
    html = sent[-1]
    assert "RSS Feed Added" in html
    assert "&amp;b=" in html and "&lt;x&gt;" in html
    assert "<x>" not in html
    assert "30 min" in html


def test_rss_add_value_error_is_escaped_and_shows_usage(sent, monkeypatch):
    def bad(url, command, interval):
        raise ValueError("unknown command <script>")
    monkeypatch.setattr(rss, "add_feed", bad)
    _run(rss.rss_add_command, "/rss_add https://e.com/f nope")
    assert "unknown command &lt;script&gt;" in sent[-2]
    assert "Add an RSS Feed" in sent[-1]


def test_rss_list_empty_state(sent, monkeypatch):
    monkeypatch.setattr(rss, "list_feeds", lambda: [])
    _run(rss.rss_list_command, "/rss_list")
    assert "No RSS feeds yet" in sent[-1]


def test_rss_list_escapes_feed_url(sent, monkeypatch):
    monkeypatch.setattr(rss, "list_feeds", lambda: [
        {"id": 1, "command": "ytupload", "interval": 15, "enabled": True,
         "url": "https://e.com/?a=1&b=<z>"}])
    _run(rss.rss_list_command, "/rss_list")
    assert "&lt;z&gt;" in sent[-1] and "<z>" not in sent[-1]
    assert "ID 1" in sent[-1]


def test_rss_remove_bad_id(sent):
    _run(rss.rss_remove_command, "/rss_remove abc")
    assert "must be a number" in sent[-1]


def test_rss_remove_not_found(sent, monkeypatch):
    monkeypatch.setattr(rss, "remove_feed", lambda feed_id: False)
    _run(rss.rss_remove_command, "/rss_remove 9")
    assert "no feed with ID" in sent[-1]


def test_rss_check_failure_is_escaped(sent, monkeypatch):
    async def boom():
        raise RuntimeError("network <down>")
    monkeypatch.setattr(rss, "check_feeds_once", boom)
    _run(rss.rss_check_command, "/rss_check")
    assert any("network &lt;down&gt;" in html for html in sent)
    assert not any("network <down>" in html for html in sent)
