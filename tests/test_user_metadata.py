"""A user's own metadata settings are embedded, even when the global switch is off.

Before the fix, metadataConverter read only the owner's global settings. A user
who turned metadata on in /usettings got an unchanged file. MOCK: no ffmpeg, no
Telegram; embed_metadata and fileType are stubbed.
"""

import asyncio

from leechbot.utility import converters


def _capture(monkeypatch, global_on=False):
    calls = []

    def fake_embed(path, **kwargs):
        calls.append((path, kwargs))
        return path

    monkeypatch.setattr(converters, "embed_metadata", fake_embed, raising=False)
    monkeypatch.setattr(converters, "fileType", lambda _f: "video")
    monkeypatch.setattr(converters.BOT.Options, "metadata_enabled", global_on, raising=False)
    monkeypatch.setattr(converters.BOT.Setting, "metadata_enabled", global_on, raising=False)
    import media_utils
    monkeypatch.setattr(media_utils, "embed_metadata", fake_embed)
    return calls


def test_user_enabled_metadata_is_embedded_with_the_users_author(monkeypatch):
    calls = _capture(monkeypatch, global_on=False)
    asyncio.run(converters.metadataConverter(
        "/tmp/Frieren - 01.mkv", enabled=True, author_template="Ana"))
    assert len(calls) == 1
    assert calls[0][1]["author"] == "Ana"


def test_user_template_overrides_the_global_one(monkeypatch):
    calls = _capture(monkeypatch, global_on=True)
    monkeypatch.setattr(converters.BOT.Options, "metadata_author", "Owner", raising=False)
    asyncio.run(converters.metadataConverter(
        "/tmp/Frieren - 01.mkv", enabled=True, author_template="Ana"))
    assert calls[0][1]["author"] == "Ana"


def test_disabled_by_the_user_embeds_nothing(monkeypatch):
    calls = _capture(monkeypatch, global_on=True)
    out = asyncio.run(converters.metadataConverter("/tmp/x.mkv", enabled=False))
    assert out == "/tmp/x.mkv" and calls == []


def test_legacy_call_still_follows_the_global_switch(monkeypatch):
    calls = _capture(monkeypatch, global_on=False)
    out = asyncio.run(converters.metadataConverter("/tmp/x.mkv"))
    assert out == "/tmp/x.mkv" and calls == []


def test_user_title_template_is_used(monkeypatch):
    calls = _capture(monkeypatch, global_on=False)
    asyncio.run(converters.metadataConverter(
        "/tmp/Frieren - 01.mkv", enabled=True, title_template="My cut"))
    assert calls[0][1]["title"] == "My cut"
