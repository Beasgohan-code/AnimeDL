"""Owner commands in commands.py as cards: /autodel, /source_health, /diag.

MOCK: uikit.reply / uikit.edit are recorders; the database, the source
providers and the MegaCloud key lookup are stubs. No network, no MongoDB.
Regression: provider and diagnostic error text went into HTML unescaped.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from animedl.telegram import decorators
from animedl.telegram.plugins import commands


class _Db:
    def __init__(self, autodel=0):
        self.autodel = autodel
        self.saved = []

    async def get_user_setting(self, uid, key, default=None):
        if key == "autodel_time":
            return self.autodel
        return default

    async def set_user_setting(self, uid, key, value):
        self.saved.append((key, value))

    async def is_user_banned(self, uid):
        return False

    async def show_channels(self):
        return []


@pytest.fixture
def world(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return SimpleNamespace(id=1, chat=SimpleNamespace(id=1))

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    return captured


def _db(monkeypatch, autodel=0):
    stub = _Db(autodel=autodel)
    monkeypatch.setattr(commands, "db", stub)
    monkeypatch.setattr(decorators, "db", stub)
    return stub


def _msg(text, user_id=None):
    from config import OWNER_ID
    return SimpleNamespace(
        text=text, command=text.split(), chat=SimpleNamespace(id=1),
        from_user=SimpleNamespace(id=OWNER_ID if user_id is None else user_id, first_name="Owner"),
    )


def _client():
    return SimpleNamespace()


# --- /autodel ----------------------------------------------------------------

def test_autodel_shows_current_value_as_a_card(world, monkeypatch):
    _db(monkeypatch, autodel=0)
    asyncio.run(commands.handle_autodel(_client(), _msg("/autodel")))
    assert "Global Auto-Delete" in world[-1]
    assert "disabled" in world[-1]


def test_autodel_sets_seconds_and_reports_minutes(world, monkeypatch):
    db = _db(monkeypatch)
    asyncio.run(commands.handle_autodel(_client(), _msg("/autodel 600")))
    assert ("autodel_time", 600) in db.saved
    assert "Auto-Delete Set" in world[-1]
    assert "about 10 min" in world[-1]


def test_autodel_zero_disables(world, monkeypatch):
    db = _db(monkeypatch)
    asyncio.run(commands.handle_autodel(_client(), _msg("/autodel 0")))
    assert ("autodel_time", 0) in db.saved
    assert "Auto-Delete Disabled" in world[-1]


def test_autodel_rejects_non_numbers_and_negatives(world, monkeypatch):
    db = _db(monkeypatch)
    asyncio.run(commands.handle_autodel(_client(), _msg("/autodel soon")))
    assert "Invalid Value" in world[-1]
    asyncio.run(commands.handle_autodel(_client(), _msg("/autodel -5")))
    assert "positive number" in world[-1]
    assert db.saved == []


# --- /source_health ----------------------------------------------------------

def test_source_health_escapes_provider_errors(world, monkeypatch):
    import anime_sources.base as base

    class _Boom:
        def search(self, q):
            raise RuntimeError("blocked <html>403</html> & retry")

    monkeypatch.setattr(base, "get_provider", lambda src: _Boom())
    asyncio.run(commands.handle_sources(_client(), _msg("/source_health")))
    final = world[-1]
    assert "Source Health" in final
    assert "&lt;html&gt;" in final
    assert "<html>403" not in final
    assert "&amp; retry" in final


def test_source_health_lists_fix_hints(world, monkeypatch):
    import anime_sources.base as base
    monkeypatch.setattr(base, "get_provider",
                        lambda src: SimpleNamespace(search=lambda q: []))
    asyncio.run(commands.handle_sources(_client(), _msg("/source_health")))
    assert "Fix a dead source" in world[-1]
    assert "ANIMEDL_HIANIME_BASE" in world[-1]


# --- /diag -------------------------------------------------------------------

def test_diag_escapes_stage_errors(world, monkeypatch):
    import anime_sources
    import anime_sources.megacloud as megacloud
    import anime_sources.streamdl as streamdl

    def broken_search(provider, query):
        raise ValueError("search <down> & more")

    monkeypatch.setattr(anime_sources, "search_provider", broken_search)
    monkeypatch.setattr(megacloud, "_decryption_key", lambda: None)
    monkeypatch.setattr(streamdl, "_find_binary", lambda: (_ for _ in ()).throw(
        RuntimeError("binary <missing>")))
    asyncio.run(commands.handle_diag(_client(), _msg("/diag")))
    final = world[-1]
    assert "Diagnostic" in final
    assert "search &lt;down&gt; &amp; more" in final
    assert "binary &lt;missing&gt;" in final
    assert "<down>" not in final
    assert "Fix the failing step" in final


def test_diag_reports_the_binary_it_found(world, monkeypatch):
    import anime_sources
    import anime_sources.megacloud as megacloud
    import anime_sources.streamdl as streamdl

    monkeypatch.setattr(anime_sources, "search_provider", lambda p, q: [])
    monkeypatch.setattr(megacloud, "_decryption_key", lambda: "abcdef123")
    monkeypatch.setattr(streamdl, "_find_binary", lambda: "/bin/N_m3u8DL-RE")
    asyncio.run(commands.handle_diag(_client(), _msg("/diag")))
    # Search returned nothing, so the pipeline is not fully OK: the verdict must say so.
    assert "Fix the failing step" in world[-1]
    assert "N_m3u8DL-RE" in world[-1]
