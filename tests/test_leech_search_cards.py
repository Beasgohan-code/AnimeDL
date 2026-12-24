"""Leech /nyaasearch and /tosho result and error cards.

MOCK: uikit.reply / uikit.edit are recorders; search_nyaa / search_tosho are
stubbed, so there is no network access.
Regression: torrent titles from third-party sites were put into HTML unescaped.
"""

import asyncio
from types import SimpleNamespace

import pytest
import requests

import uikit
from leechbot import OWNER
from leechbot.commands import nyaa, tosho


class _Sent:
    def __init__(self, html):
        self.html = html


@pytest.fixture
def sent(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return _Sent(html_text)

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    return captured


def _msg(text, owner=True):
    return SimpleNamespace(
        text=text, command=text.split(), chat=SimpleNamespace(id=OWNER if owner else 999),
        from_user=SimpleNamespace(id=OWNER if owner else 999),
    )


def _run(coro):
    return asyncio.run(coro)


def test_nyaa_usage_card(sent):
    _run(nyaa.nyaa_search_command(None, _msg("/nyaasearch")))
    assert "Nyaa Search" in sent[-1]
    assert "Usage" in sent[-1]


def test_nyaa_results_escape_titles(sent, monkeypatch):
    entries = [{"title": "Show A & B <x>", "size": "1 GB", "seeders": 3,
                "link": "magnet:?xt=1", "magnet": "magnet:?xt=1"}]
    monkeypatch.setattr(nyaa, "search_nyaa", lambda q, limit=8: entries)
    _run(nyaa.nyaa_search_command(None, _msg("/nyaa frieren")))
    html = sent[-1]
    assert "Show A &amp; B &lt;x&gt;" in html
    assert "Show A & B <x>" not in html
    assert "Tap a torrent" in html


def test_nyaa_empty_results_card(sent, monkeypatch):
    monkeypatch.setattr(nyaa, "search_nyaa", lambda q, limit=8: [])
    _run(nyaa.nyaa_search_command(None, _msg("/nyaa nothing")))
    assert "No Torrents" in sent[-1]


def test_nyaa_unreachable_suggests_tosho(sent, monkeypatch):
    def boom(q, limit=8):
        raise requests.exceptions.ConnectionError("Max retries exceeded: Name or service not known")
    monkeypatch.setattr(nyaa, "search_nyaa", boom)
    _run(nyaa.nyaa_search_command(None, _msg("/nyaa frieren")))
    assert "Nyaa Unreachable" in sent[-1]
    assert "/tosho frieren" in sent[-1]


def test_tosho_usage_card(sent):
    _run(tosho.tosho_search_command(None, _msg("/tosho")))
    assert "AnimeTosho Search" in sent[-1]


def test_tosho_results_escape_titles(sent, monkeypatch):
    entries = [{"title": "Frieren & <friends>", "size": "2 GB", "ddl": True,
                "url": "https://x.example/a", "link": "https://x.example/a"}]
    monkeypatch.setattr(tosho, "search_tosho", lambda q, limit=8: entries)
    _run(tosho.tosho_search_command(None, _msg("/tosho frieren")))
    html = sent[-1]
    assert "Frieren &amp; &lt;friends&gt;" in html
    assert "Frieren & <friends>" not in html
    assert "AnimeTosho Results" in html


def test_tosho_empty_card(sent, monkeypatch):
    monkeypatch.setattr(tosho, "search_tosho", lambda q, limit=8: [])
    _run(tosho.tosho_search_command(None, _msg("/tosho zzz")))
    assert "No Results" in sent[-1]
