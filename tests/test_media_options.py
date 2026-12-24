"""Regression tests for output containers, metadata, and file pictures."""
import asyncio
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://example.invalid")

import media_utils


def test_metadata_command_and_templates_are_safe():
    command = media_utils.build_metadata_command(
        "input.mkv", "output.mkv", title="Episode 1", author="Ada", caption="A caption",
    )
    assert command[:2] == ["ffmpeg", "-y"]
    assert ["-c", "copy"] == command[command.index("-c"):command.index("-c") + 2]
    assert "title=Episode 1" in command
    assert "artist=Ada" in command
    assert "comment=A caption" in command
    assert command[-1] == "output.mkv"

    rendered = media_utils.render_template(
        "{title} / {filename} / {unknown}", title="Show", filename="episode.mkv",
    )
    assert rendered == "Show / episode.mkv /"
    assert media_utils.normalize_output_format("AVI") == "mp4"
    assert media_utils.normalize_picture_mode("disabled") == "Off"


def test_metadata_remux_is_atomic_and_preserves_original_on_failure(tmp_path):
    source = tmp_path / "episode.mkv"
    source.write_bytes(b"original")

    def success(command, **kwargs):
        Path(command[-1]).write_bytes(b"remuxed")
        return SimpleNamespace(returncode=0, stderr="")

    result = media_utils.embed_metadata(
        source, title="Episode", author="Ada", caption="Caption", runner=success,
    )
    assert result == str(source)
    assert source.read_bytes() == b"remuxed"
    assert not list(tmp_path.glob("*.metadata-*"))

    source.write_bytes(b"original-again")

    def failure(command, **kwargs):
        return SimpleNamespace(returncode=1, stderr="mux failed")

    result = media_utils.embed_metadata(source, title="Episode", runner=failure)
    assert result == str(source)
    assert source.read_bytes() == b"original-again"
    assert not list(tmp_path.glob("*.metadata-*"))


def test_video_converter_converts_to_the_selected_container(tmp_path, monkeypatch):
    import leechbot.utility  # noqa: F401
    from leechbot.utility import converters
    from leechbot.utility.variables import BOT

    source = tmp_path / "episode.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr(BOT.Options, "video_out", "mkv")
    monkeypatch.setattr(BOT.Setting, "video_out", "mkv")
    monkeypatch.setattr(BOT.Options, "convert_quality", False)
    monkeypatch.setattr(converters.GPUtil, "getAvailable", lambda: [])

    class Process:
        returncode = 0

        def poll(self):
            return 0

    def popen(command):
        Path(command[-1]).write_bytes(b"converted")
        return Process()

    monkeypatch.setattr(converters.subprocess, "Popen", popen)
    result = asyncio.run(converters.videoConverter(str(source), update_status=False))
    assert result == str(tmp_path / "episode.mkv")
    assert Path(result).read_bytes() == b"converted"
    assert not source.exists()

    # The selected container is a true no-op; the other container is not.
    monkeypatch.setattr(converters.subprocess, "Popen", lambda command: pytest.fail("unexpected conversion"))
    assert asyncio.run(converters.videoConverter(result, update_status=False)) == result


def _picture_settings(monkeypatch, mode, custom=False):
    from leechbot.utility.variables import BOT, Paths

    monkeypatch.setattr(BOT.Setting, "file_picture_mode", mode)
    monkeypatch.setattr(BOT.Options, "file_picture_mode", mode)
    monkeypatch.setattr(BOT.Setting, "thumbnail", custom)
    return Paths


def test_picture_modes_off_custom_and_auto(tmp_path, monkeypatch):
    import leechbot.utility  # noqa: F401
    from leechbot.utility import helper

    video = tmp_path / "episode.mkv"
    video.write_bytes(b"video")
    custom = tmp_path / "custom.jpg"
    custom.write_bytes(b"custom")
    paths = _picture_settings(monkeypatch, "Off", custom=True)
    monkeypatch.setattr(paths, "THMB_PATH", str(custom))
    monkeypatch.setattr(paths, "VIDEO_FRAME", str(tmp_path / "frame.jpg"))
    monkeypatch.setattr(paths, "HERO_IMAGE", "")
    monkeypatch.setattr(paths, "thumbnail_ytdl", str(tmp_path / "downloads"))
    calls = []

    def runner(command, **kwargs):
        calls.append(command[0])
        if command[0] == "ffprobe":
            return SimpleNamespace(returncode=0, stdout="12.5\n", stderr="")
        if command[0] == "ffmpeg":
            Path(command[-1]).write_bytes(b"frame")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", runner)
    thumb, duration = helper.thumbMaintainer(str(video))
    assert thumb is None
    assert duration == 12.5
    assert calls == ["ffprobe"]

    _picture_settings(monkeypatch, "Custom", custom=True)
    thumb, duration = helper.thumbMaintainer(str(video))
    assert thumb == str(custom)
    assert duration == 12.5
    assert calls == ["ffprobe", "ffprobe"]

    _picture_settings(monkeypatch, "Auto", custom=False)
    thumb, duration = helper.thumbMaintainer(str(video))
    assert thumb == str(tmp_path / "frame.jpg")
    assert Path(thumb).read_bytes() == b"frame"
    assert duration == 12.5


def test_upload_caption_uses_metadata_template_and_escapes_html(monkeypatch):
    import leechbot.utility  # noqa: F401
    from leechbot.uploader import telegram
    from leechbot.utility.variables import BOT

    monkeypatch.setattr(BOT.Options, "caption", "code")
    monkeypatch.setattr(BOT.Setting, "metadata_enabled", True)
    monkeypatch.setattr(BOT.Setting, "metadata_caption", "{title} by {author}")
    monkeypatch.setattr(BOT.Setting, "metadata_author", "Ada")
    monkeypatch.setattr(BOT.Setting, "prefix", "")
    monkeypatch.setattr(BOT.Setting, "suffix", "")
    caption = telegram._caption_for_upload("A <B>.mkv")
    assert caption == "<code>A &lt;B&gt;.mkv by Ada</code>"


def test_metadata_text_input_and_callback_routes(monkeypatch):
    import leechbot.utility  # noqa: F401
    from leechbot import handlers
    from leechbot.callbacks import dispatcher
    from leechbot.utility.variables import BOT

    for field in ("title", "author", "caption"):
        monkeypatch.setattr(BOT.State, f"metadata_{field}", False)
    monkeypatch.setattr(BOT.State, "metadata_title", True)

    class Message:
        text = "{title} — {author}"

        def __init__(self):
            self.replies = []
            self.deleted = False

        async def reply_text(self, text, **kwargs):
            self.replies.append(text)

        async def delete(self):
            self.deleted = True

    message = Message()
    asyncio.run(handlers.handle_text_input(None, message))
    assert BOT.Setting.metadata_title == "{title} — {author}"
    assert BOT.Options.metadata_title == "{title} — {author}"
    assert not BOT.State.metadata_title
    assert message.deleted

    class CallbackMessage:
        id = 1
        chat = SimpleNamespace(id=10)

        async def edit_text(self, *args, **kwargs):
            return self

    class Callback:
        data = "picture-off"
        message = CallbackMessage()

        async def answer(self, *args, **kwargs):
            return None

    async def thumb_menu(client, query):
        return None

    monkeypatch.setattr(dispatcher, "_handle_thumb_settings", thumb_menu)
    asyncio.run(dispatcher.handle_callback(None, Callback()))
    assert BOT.Setting.file_picture_mode == "Off"
    assert BOT.Options.file_picture_mode == "Off"


def test_anime_upload_honors_off_picture_mode(tmp_path, monkeypatch):
    import leechbot.utility  # noqa: F401
    from animedl.telegram import download
    from animedl.telegram import rich_cards
    from leechbot.utility import helper
    from leechbot.utility.variables import BOT

    source = tmp_path / "episode.mkv"
    source.write_bytes(b"video")
    monkeypatch.setattr(BOT.Setting, "media_options_enabled", True)
    monkeypatch.setattr(BOT.Setting, "metadata_enabled", False)
    monkeypatch.setattr(BOT.Options, "metadata_enabled", False)
    monkeypatch.setattr(BOT.Setting, "thumbnail", False)
    monkeypatch.setattr(BOT.Setting, "file_picture_mode", "Off")
    monkeypatch.setattr(BOT.Options, "file_picture_mode", "Off")
    monkeypatch.setattr(BOT.Setting, "video_out", "mkv")
    monkeypatch.setattr(BOT.Options, "video_out", "mkv")
    monkeypatch.setattr(BOT.Options, "convert_video", False)
    monkeypatch.setattr(helper, "thumbMaintainer", lambda *args, **kwargs: (None, 0))

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            self.progress_queue.put({
                "finished": True, "filename": str(source), "title": "Episode <1>",
            })

    class Client:
        def __init__(self):
            self.documents = []

        async def send_document(self, chat_id, **kwargs):
            self.documents.append(kwargs)
            return SimpleNamespace(id=99)

        async def get_chat(self, chat_id):
            return SimpleNamespace(type="group")

    class Status:
        id = 7
        chat = SimpleNamespace(id=10)

        async def edit_text(self, *args, **kwargs):
            return self

    async def show_card(client, target, card, edit=True):
        return target

    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(rich_cards, "show_card", show_card)
    client = Client()
    status = Status()
    message = SimpleNamespace(chat=SimpleNamespace(id=10))
    messages, _ = asyncio.run(download.__handle_download_internal(
        client, message, "catalog://show/1", status,
        False, "auto", 10, None, None, None, None, 10, None, False,
    ))
    assert len(messages) == 1
    assert len(client.documents) == 1
    assert client.documents[0]["thumb"] is None
    assert client.documents[0]["caption"] == "Episode &lt;1&gt;"
