"""Regression tests for persistent media settings and public log cleanup."""
import asyncio
import os
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://example.invalid")


class _MemoryDB:
    def __init__(self):
        self.documents = {7: {"anime_keep": "untouched"}}

    async def get_user_setting(self, user_id, key, default=None):
        return self.documents.get(int(user_id), {}).get(key, default)

    async def set_user_setting(self, user_id, key, value):
        self.documents.setdefault(int(user_id), {})[key] = value


def _preserve_settings(monkeypatch):
    from leechbot.utility import preferences
    from leechbot.utility.variables import BOT

    for name in preferences._FIELDS:
        monkeypatch.setattr(BOT.Setting, name, getattr(BOT.Setting, name))
    for name in (
        "video_out", "file_picture_mode", "metadata_enabled", "metadata_title",
        "metadata_author", "metadata_caption", "convert_video", "convert_quality",
        "is_split", "stream_upload", "caption", "ytdl_format",
    ):
        monkeypatch.setattr(BOT.Options, name, getattr(BOT.Options, name))


def test_media_preferences_merge_per_user_and_reload(monkeypatch):
    from leechbot.utility import preferences
    from leechbot.utility.variables import BOT

    _preserve_settings(monkeypatch)
    database = _MemoryDB()
    monkeypatch.setattr(preferences, "_database", lambda: database)

    assert asyncio.run(preferences.save_preferences(42, {
        "video_out": "MKV", "file_picture_mode": "disabled",
        "metadata_enabled": "yes", "metadata_title": "{title} {episode}",
    }))
    stored = database.documents[42][preferences.STORAGE_KEY]
    assert stored["video_out"] == "mkv"
    assert stored["file_picture_mode"] == "Off"
    assert stored["metadata_enabled"] is True
    assert database.documents[7]["anime_keep"] == "untouched"

    BOT.Setting.video_out = "mp4"
    BOT.Options.video_out = "mp4"
    BOT.Setting.file_picture_mode = "Auto"
    loaded = asyncio.run(preferences.load_preferences(42))
    assert loaded["video_out"] == "mkv"
    assert BOT.Setting.video_out == "mkv"
    assert BOT.Options.video_out == "mkv"
    assert BOT.Setting.file_picture_mode == "Off"
    assert BOT.Options.file_picture_mode == "Off"
    assert BOT.Setting.metadata_enabled is True
    assert BOT.Options.metadata_enabled is True
    assert BOT.Setting.media_options_enabled is True


def test_missing_user_does_not_touch_other_users(monkeypatch):
    from leechbot.utility import preferences

    database = _MemoryDB()
    monkeypatch.setattr(preferences, "_database", lambda: database)
    assert asyncio.run(preferences.load_preferences(99)) == {}
    assert 99 not in database.documents


def test_global_and_personal_preferences_do_not_leak_between_users(monkeypatch):
    from types import SimpleNamespace
    from leechbot.utility import preferences
    from leechbot.utility.variables import BOT

    _preserve_settings(monkeypatch)
    database = _MemoryDB()
    monkeypatch.setattr(preferences, "_database", lambda: database)

    async def scenario():
        assert await preferences.save_preferences(42, {"video_out": "MKV"})
        assert await preferences.save_preferences(0, {"caption": "Bold"})
        # Simulate stale runtime values from another request before loading a
        # sparse global document.  The global caption must win, while the
        # personal video format must not leak into the owner panel.
        BOT.Setting.video_out = "mkv"
        BOT.Setting.caption = "Italic"
        await preferences.load_global_preferences()
        assert BOT.Setting.caption == "Bold"
        assert BOT.Setting.video_out == preferences.DEFAULTS["video_out"]

        target = SimpleNamespace(from_user=SimpleNamespace(id=42))
        await preferences.load_for(target)
        assert BOT.Setting.video_out == "mkv"
        assert BOT.Setting.caption == preferences.DEFAULTS["caption"]

    asyncio.run(scenario())


def test_public_log_tail_is_neutral_but_internal_tail_is_raw(tmp_path, monkeypatch):
    import console_api

    log = tmp_path / "leechbot.log"
    log.write_text("2026-12-06 10:00:00 - worker - ERROR - ffmpeg and yt-dlp failed\n")
    monkeypatch.setattr(console_api.config, "LOGS_PATH", tmp_path)
    monkeypatch.setattr(console_api, "REPO_ROOT", tmp_path)

    raw = console_api.tail_logs()
    public = console_api.tail_logs(public=True)
    assert "ffmpeg" in raw[0]["text"]
    assert "yt-dlp" in raw[0]["text"]
    assert "ffmpeg" not in public[0]["text"].lower()
    assert "yt-dlp" not in public[0]["text"].lower()
    assert "download service" in public[0]["text"]


def test_console_snapshot_contains_media_settings(monkeypatch):
    import console_api

    setting = SimpleNamespace(
        stream_upload="media", convert_video="Yes", split_video="Split",
        caption="Regular", video_out="mkv", file_picture_mode="Off",
        metadata_enabled=True, metadata_title="{title}", metadata_author="Ada",
        metadata_caption="{title} caption", prefix="pre", suffix="post",
        thumbnail=False, photo_mode="Group", auto_delete=False,
        auto_delete_delay=30,
    )
    options = SimpleNamespace(video_out="mp4", bandwidth_limit="")
    fake = SimpleNamespace(BOT=SimpleNamespace(Setting=setting, Options=options))
    monkeypatch.setattr(console_api, "_leech", lambda: fake)
    settings = console_api._settings()
    assert settings["video_out"] == "mkv"
    assert settings["file_picture_mode"] == "Off"
    assert settings["metadata_enabled"] is True
    assert settings["metadata_title"] == "{title}"
    assert settings["prefix"] == "pre"
