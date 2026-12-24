"""Owner settings panel (/manage, /settings) built by send_settings.

MOCK: uikit.edit_where / uikit.reply are recorders; the anime database is a
stub. No Telegram calls and no MongoDB connection.
Regression: the Upload button sent the CURRENT mode, so pressing it did nothing.
"""

import asyncio
import re

import pytest

import uikit
from animedl.core import database
from leechbot.utility import helper
from leechbot.utility.variables import BOT

ROUTES_BEFORE = {
    "photo_mode", "autodelete", "screenshot", "toggle_dm_copy", "video", "caption",
    "thumb", "metadata", "set-prefix", "set-suffix", "toggle_ongoing",
    "toggle_mapping_mode", "toggle_active_source", "open_fmt", "start_back", "close",
}


class _Stub:
    async def get_user_setting(self, user_id, key, default=None):
        return {"ongoing_enabled": True, "mapping_batch_mode": False,
                "active_source": "animetsu"}.get(key, default)


@pytest.fixture
def panel(monkeypatch):
    captured = []

    async def fake_edit_where(client, chat_id, msg_id, html_text, **kwargs):
        captured.append(html_text)

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)

    async def no_dm():
        return False

    monkeypatch.setattr(uikit, "edit_where", fake_edit_where)
    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(helper, "_dm_copy_flag", no_dm)
    monkeypatch.setattr(database, "db", _Stub())
    return captured


def _callbacks(html):
    return re.findall(r'data="([^"]+)"', html)


def _render(panel, upload_media):
    BOT.Options.stream_upload = upload_media
    BOT.Setting.stream_upload = "Media" if upload_media else "Document"
    asyncio.run(helper.send_settings(None, type("M", (), {"chat": type("C", (), {"id": 1})()})(),
                                     5, False))
    return panel[-1]


def test_upload_button_switches_to_the_other_mode_when_media(panel):
    html = _render(panel, upload_media=True)
    upload = [c for c in _callbacks(html) if c in ("media", "document")]
    assert upload == ["document"]          # pressing it switches TO document


def test_upload_button_switches_to_the_other_mode_when_document(panel):
    html = _render(panel, upload_media=False)
    upload = [c for c in _callbacks(html) if c in ("media", "document")]
    assert upload == ["media"]


def test_every_existing_route_is_still_present(panel):
    html = _render(panel, upload_media=True)
    present = set(_callbacks(html)) - {"media", "document"}
    assert present == ROUTES_BEFORE


def test_summary_is_grouped_into_sections(panel):
    html = _render(panel, upload_media=True)
    assert "Owner Settings" in html
    assert "Uploads" in html and "Media" in html and "Anime" in html
    assert "Auto-download" in html


def test_anime_rows_hidden_when_anime_settings_unavailable(panel, monkeypatch):
    class Broken:
        async def get_user_setting(self, *a, **k):
            raise RuntimeError("db down")
    monkeypatch.setattr(database, "db", Broken())
    html = _render(panel, upload_media=True)
    assert "toggle_ongoing" not in html
    assert "📡 Anime" not in html
    assert "Owner Settings" in html
