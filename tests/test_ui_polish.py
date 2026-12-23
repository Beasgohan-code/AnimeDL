"""Regression guards for the rich transfer UI and engine-anonymity policy."""
import os
import asyncio
from collections import deque
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://example.invalid")

import uikit
from animedl.telegram.rich_cards import (
    _classic_fallback,
    download_status_card,
    progress_card,
    start_card,
)


ENGINE_NAMES = ("yt-dlp", "yt_dlp", "aria2", "aria2c", "ffmpeg", "ffprobe",
                "gallery-dl", "n_m3u8dl-re", "moviepy", "megadl", "libtorrent")


def _assert_no_engine_names(value: str) -> None:
    lowered = value.lower()
    for name in ENGINE_NAMES:
        assert name not in lowered, (name, value)


def test_progress_panel_is_rich_neutral_and_bounded():
    panel = uikit.progress_panel(
        "<b>ffmpeg megadl transfer</b>", 42, "yt-dlp", "aria2",
        "1 MB", "N_m3u8DL-RE", "libtorrent",
    )
    _assert_no_engine_names(panel)
    assert "Engine" not in panel
    assert "42.0%" in panel
    assert "▰" in panel and "▱" in panel
    assert "<table" in panel

    clamped = uikit.progress_panel("x" * 5000, 100, "1 MB/s", "0s", "2 MB", "2 MB")
    assert len(clamped) <= uikit.TEXT_LIMIT
    assert "▰" in clamped and "100.0%" in clamped
    assert "0.0%" in uikit.progress_panel("", float("nan"), "", "", "", "")


def test_download_cards_hide_engine_metadata_and_clamp_legacy_text():
    card = progress_card(
        "📦 Batch download",
        "Aria2c is downloading",
        42,
        [("Engine", "FFmpeg"), ("Handler", "yt-dlp"), ("Quality", "720")],
    )
    _assert_no_engine_names(card)
    assert "Engine" not in card and "Handler" not in card
    assert "Quality" in card and "720" in card
    assert card.index("<table") < card.index("<footer>")
    assert len(card) <= uikit.TEXT_LIMIT

    legacy = download_status_card(
        "<blockquote>❌ yt-dlp and ffmpeg failed<br>" + "x" * 5000 + "</blockquote>"
    )
    _assert_no_engine_names(legacy)
    assert len(legacy) <= uikit.TEXT_LIMIT
    assert legacy.count("<blockquote>") == legacy.count("</blockquote>")
    assert legacy.count("<b>") == legacy.count("</b>")
    assert len(_classic_fallback(legacy)) <= uikit.TEXT_LIMIT


def test_start_card_does_not_advertise_download_engines():
    user = type("User", (), {"first_name": "Ada", "last_name": ""})()
    card = start_card(user)
    _assert_no_engine_names(card)
    assert "Downloads" in card


def test_console_task_and_activity_are_neutral(monkeypatch):
    import console_api

    monkeypatch.setattr(console_api, "_leech", lambda: None)
    monkeypatch.setattr(console_api, "_progress", {
        "at": console_api.time.monotonic(),
        "percent": 25,
        "engine": "yt-dlp",
        "name": "Episode",
    })
    task = console_api._task()
    assert task["active"] is True
    assert task["engine"] == "transfer"
    _assert_no_engine_names(str(task))

    monkeypatch.setattr(console_api, "_activity", deque())
    console_api.add_activity("aria2 failed; ffmpeg retrying")
    assert console_api._activity
    _assert_no_engine_names(console_api._activity[0]["text"])


def test_console_health_is_aggregate_not_an_inventory(monkeypatch):
    import console_api

    monkeypatch.setattr(console_api, "_engines", lambda: [
        {"name": "yt-dlp", "ok": True},
        {"name": "ffmpeg", "ok": False},
    ])
    health = console_api._service_health()
    assert health == {"ready": 1, "total": 2, "ok": False}
    _assert_no_engine_names(str(health))


def test_separate_log_channel_still_updates_user_card(monkeypatch):
    from animedl.telegram import download

    class FailingDownloader:
        def __init__(self, *args, **kwargs):
            pass

        def download_episode(self, *args, **kwargs):
            raise RuntimeError("yt-dlp boom")

    class Client:
        async def edit_message_text(self, *args, **kwargs):
            raise RuntimeError("rich edit unavailable")

    class Status:
        photo = None
        caption = None

        def __init__(self, message_id, chat_id):
            self.id = message_id
            self.chat = SimpleNamespace(id=chat_id)
            self.edits = []

        async def edit_text(self, text, **kwargs):
            self.edits.append(text)
            return self

    monkeypatch.setattr(download, "AnimeTVDownloader", FailingDownloader)
    user = Status(8, 10)
    log = Status(7, 20)
    message = SimpleNamespace(chat=SimpleNamespace(id=10))
    asyncio.run(download.__handle_download_internal(
        Client(), message, "https://example.invalid/episode", log,
        False, "auto", 10, 20, None, None, None, 10, None, False,
        user_status_msg=user,
    ))
    assert any("boom" in text for text in user.edits), user.edits
    for text in user.edits:
        _assert_no_engine_names(text)
