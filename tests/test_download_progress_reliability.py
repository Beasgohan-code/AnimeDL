"""Regression tests for shared download progress and source recovery."""
import os
import queue
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://example.invalid")
os.environ["ANIMEDL_ANISKIP"] = "0"

from animedl.core.progress import format_eta, parse_progress_line
from animedl.telegram.download import _transfer_progress
from animedl.telegram.rich_cards import download_status_card


def test_shared_parser_handles_bytes_segments_and_eta():
    byte_line = "12.5 MB / 100 MB 12.5% - 2.5 MB/s"
    parsed = parse_progress_line(byte_line)
    assert parsed == {
        "percent": "12.5%", "speed": "2.5 MB/s",
        "downloaded": "12.5MB", "total": "100MB",
    }
    assert format_eta(parsed["speed"], parsed["downloaded"], parsed["total"]) == "35s"
    assert parse_progress_line("50% - 2 MB/sec 25MB/50MB")["speed"] == "2 MB/s"

    segment_line = (
        "Vid 1920x1080 | 2657 Kbps | 23.974 ------ "
        "1/175 0.57% - 1.70MBps 00:03:22"
    )
    segments = parse_progress_line(segment_line)
    assert segments["downloaded"] == "1 seg"
    assert segments["total"] == "175 seg"
    assert segments["speed"] == "1.70 MB/s"
    bitrate_only = parse_progress_line("Vid 2657 Kbps 1/2 50%")
    assert bitrate_only["speed"] == "0 MB/s"
    assert parse_progress_line("download complete") is None


def test_transfer_fragment_is_escaped_and_is_a_complete_card():
    fragment = _transfer_progress(
        "A <title> & more", "42%", "2 MB/s", "50 MB", "100 MB",
    )
    assert "A &lt;title&gt; &amp; more" in fragment
    assert "42.0%" in fragment
    assert "📥 Downloading…" in fragment
    assert "💾 50 MB / 100 MB" in fragment
    assert "⚡ 2 MB/s · ⏳" in fragment
    assert "[■■■■■■■■□□□□□□□□□□□□]" in fragment
    assert "<table" not in fragment
    assert len(fragment) <= 3900
    segments = _transfer_progress("Episode", 50, "1 MB/s", "1 seg", "175 seg")
    assert "1 seg / 175 seg" in segments


def test_live_card_bar_is_bounded_and_upload_heading_differs():
    from animedl.telegram.download import _live_bar, _transfer_progress as tp
    assert _live_bar(0) == "[" + "□" * 20 + "]"
    assert _live_bar(100) == "[" + "■" * 20 + "]"
    assert _live_bar(250) == "[" + "■" * 20 + "]"
    assert "📤 Uploading…" in tp("Episode", 10, "1 MB/s", "1 MB", "10 MB", upload=True)


def test_legacy_markdown_status_is_rendered_as_html_without_asterisks():
    from richgram import rich_caption

    card = download_status_card(
        "📥 **Downloading: Example [720p]**\nPlease wait...",
        title="📥 **Download**",
    )
    assert "<b>Downloading: Example [720p]</b>" in card
    assert "<b>Download</b>" in card
    assert "**" not in card
    fallback = rich_caption(card)
    assert "**" not in fallback
    assert "Downloading: Example [720p]" in fallback


def test_explicit_legacy_progress_template_remains_supported(monkeypatch):
    monkeypatch.setenv("PROGRESS_BAR", "<b>{title}</b> {bar} {current}/{total}")
    fragment = _transfer_progress("A <title>", "25%", "1 MB/s", "1 MB", "4 MB")
    assert "A &lt;title&gt;" in fragment
    assert "25.0%" in fragment
    assert "1 MB/4 MB" in fragment


def test_stream_downloader_forwards_quality_and_combines_ffmpeg_headers(monkeypatch, tmp_path):
    import anime_sources.streamdl as streamdl

    binary = tmp_path / "N_m3u8DL-RE"
    binary.write_text("fake")
    monkeypatch.setattr(streamdl, "_find_binary", lambda: str(binary))
    monkeypatch.setattr(streamdl, "_binary_version", lambda _binary: ())
    monkeypatch.setattr(streamdl, "check_disk_space", lambda **kwargs: (float("inf"), True))
    captured = {}

    class Process:
        stdout = []
        returncode = 0

        def __init__(self, cmd, **kwargs):
            captured["cmd"] = cmd
            task_dir = Path(cmd[cmd.index("--save-dir") + 1])
            save_name = cmd[cmd.index("--save-name") + 1]
            (task_dir / f"{save_name}.mkv").write_bytes(b"video")

        def wait(self):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(streamdl.subprocess, "Popen", Process)
    result = streamdl.download_stream(
        "https://example.invalid/master.m3u8", {"Referer": "https://example.invalid/"},
        tmp_path, "episode", "Episode", queue.Queue(), quality="720",
    )
    assert Path(result).exists()
    cmd = captured["cmd"]
    assert cmd[cmd.index("-sv") + 1] == "res='720':for=best"
    assert "--auto-select" not in cmd
    assert streamdl._ffmpeg_header_args(
        ["-H", "User-Agent: test", "-H", "Referer: https://example.invalid/"]
    ) == ["-headers", "User-Agent: test\r\nReferer: https://example.invalid/\r\n"]


def test_direct_playlist_retries_without_video_selector(monkeypatch, tmp_path):
    import anime_sources.streamdl as streamdl

    binary = tmp_path / "N_m3u8DL-RE"
    binary.write_text("fake")
    monkeypatch.setattr(streamdl, "_find_binary", lambda: str(binary))
    monkeypatch.setattr(streamdl, "_binary_version", lambda _binary: ())
    monkeypatch.setattr(streamdl, "check_disk_space", lambda **kwargs: (float("inf"), True))
    commands = []

    class Process:
        def __init__(self, cmd, **kwargs):
            commands.append(cmd)
            self.returncode = 1 if "-sv" in cmd else 0
            self.stdout = (
                ["Unhandled exception: No stream found to download"]
                if self.returncode else []
            )
            if not self.returncode:
                task_dir = Path(cmd[cmd.index("--save-dir") + 1])
                save_name = cmd[cmd.index("--save-name") + 1]
                (task_dir / f"{save_name}.mkv").write_bytes(b"video")

        def wait(self):
            return self.returncode

        def poll(self):
            return self.returncode

    monkeypatch.setattr(streamdl.subprocess, "Popen", Process)
    result = streamdl.download_stream(
        "https://example.invalid/variant.m3u8", {}, tmp_path, "episode",
        "Episode", queue.Queue(), quality="720",
    )
    assert Path(result).exists()
    assert len(commands) == 2
    assert "-sv" in commands[0]
    assert "-sv" not in commands[1]
    assert "--auto-select" in commands[1]


def test_provider_tries_another_stream_after_a_failed_download(monkeypatch, tmp_path):
    import anime_sources as engine
    from anime_sources.base import ResolvedEpisode
    import anime_sources.base as base

    class Provider:
        id = "hianime"
        name = "Hianime"

        def resolve(self, url, mode="sub"):
            return ResolvedEpisode(
                title="Example", ep_num="1",
                streams=[
                    {"quality": "720", "url": "https://bad.invalid/720.m3u8"},
                    {"quality": "1080", "url": "https://good.invalid/1080.m3u8"},
                ],
            )

    monkeypatch.setattr(engine, "provider_id_for_url", lambda url: "hianime")
    monkeypatch.setattr(engine, "get_provider", lambda provider_id: Provider())
    monkeypatch.setattr(base, "cached_streams", lambda key, fetch, *args: fetch(*args))
    monkeypatch.setattr("anime_sources.aniskip.maybe_add_chapters", lambda *args: False)
    calls = []

    def fake_download(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("first stream unavailable")
        output = Path(kwargs["task_dir"]) / f"{kwargs['save_name']}.mkv"
        output.write_bytes(b"video")
        return str(output)

    monkeypatch.setattr(engine, "download_stream", fake_download)
    events = queue.Queue()
    assert engine.download_provider_episode(
        "hianime://example?ep=1", tmp_path, events, quality="720",
    ) is True
    assert len(calls) == 2
    assert [call["quality"] for call in calls] == ["720", "1080"]
    assert any(event.get("finished") for event in list(events.queue))
    assert not any("error" in event for event in list(events.queue))


def test_hianime_transport_failure_is_bounded_and_descriptive(monkeypatch):
    from anime_sources.base import SourceError
    from anime_sources.hianime import HianimeSource

    source = HianimeSource()
    calls = []

    class Curl:
        def get(self, *args, **kwargs):
            calls.append(args[0])
            raise TimeoutError("connection timed out")

    monkeypatch.setattr(source, "_curl", lambda: Curl())
    with pytest.raises(SourceError, match="connection timed out") as error:
        source._get("https://hianime.invalid/api/episodes")
    assert len(calls) == 2
    assert "hianime.invalid" in str(error.value)


def test_tls_fallback_preserves_transport_diagnostic(monkeypatch):
    import anime_sources.base as base

    monkeypatch.setattr(base, "curl_session", lambda: None)

    class BrokenSession:
        def get(self, *args, **kwargs):
            raise TimeoutError("connection timed out")

    monkeypatch.setattr(base, "http_session", lambda: BrokenSession())
    with pytest.raises(base.SourceError, match="connection timed out") as error:
        base.tls_get("https://source.invalid/episode")
    assert "source.invalid" in str(error.value)


def test_progress_coordinator_deduplicates_telegram_message_identity(monkeypatch):
    import asyncio
    from animedl.telegram import download

    class Status:
        def __init__(self, message_id, chat_id):
            self.id = message_id
            self.chat = SimpleNamespace(id=chat_id)

    first = Status(7, 10)
    # A client may return a fresh Message object after an edit.  It is still
    # the same Telegram message and must not become a second progress card.
    second = Status(7, 10)
    calls = []

    async def fake_show(client, target, text, *, edit=True, title="📥 Download"):
        calls.append((target.chat.id, target.id, title, text))
        return target

    monkeypatch.setattr(download, "_show_download_status", fake_show)

    async def scenario():
        state = download._ProgressState(first, second)
        await state.publish(object(), "<b>42.0%</b>")
        await state.publish(object(), "<b>42.0%</b>")  # throttled duplicate
        await state.publish(object(), "<b>done</b>", title="done", force=True)

    asyncio.run(scenario())
    assert len(calls) == 2
    assert [call[2] for call in calls] == ["📥 Downloading…", "done"]
    assert all(call[:2] == (10, 7) for call in calls)


def test_download_publishes_one_live_and_one_final_card(monkeypatch):
    import asyncio
    import time
    from animedl.telegram import download

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            self.progress_queue.put({
                "percent": "50%", "title": "Episode",
                "speed": "1 MB/s", "downloaded": "1 MB", "total": "2 MB",
            })
            time.sleep(0.65)
            return False

    class Status:
        id = 7
        chat = SimpleNamespace(id=10)

    calls = []

    async def fake_show(client, target, text, *, edit=True, title="📥 Download"):
        calls.append((target.id, title))
        # Simulate a client returning a fresh object for the same Telegram
        # message after every edit.
        return Status()

    async def fake_rendered(client, target, text, markup=None, *, edit=True, **kwargs):
        # Live transfer cards are complete cards and use the rendered path.
        calls.append((target.id, "📥 Downloading…"))
        return Status()

    import animedl.telegram.rich_cards as rich_cards
    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(download, "_show_download_status", fake_show)
    monkeypatch.setattr(rich_cards, "show_card", fake_rendered)
    asyncio.run(download._handle_download(
        object(), SimpleNamespace(chat=SimpleNamespace(id=10)),
        "https://example.invalid/episode", Status(), quality="auto", chat_id=10,
    ))
    assert [title for _message_id, title in calls] == [
        "📥 Downloading…", "📥 Downloading…", "📥 Downloading…",
    ]


def test_batch_final_card_uses_shared_coordinator_without_rewrapping(monkeypatch):
    import asyncio
    from animedl.telegram import download
    from animedl.telegram import rich_cards

    status = SimpleNamespace(id=7, chat=SimpleNamespace(id=10))
    state = download._ProgressState(status, status)
    state.shared = True
    results = download.EpisodeBatchResults(progress_state=state)
    card = "<h3>Batch complete</h3><footer>AnimeDL</footer>"
    calls = []

    async def fake_show_card(client, target, text, markup=None, **kwargs):
        calls.append((target, text, kwargs))
        return target

    monkeypatch.setattr(rich_cards, "show_card", fake_show_card)
    asyncio.run(download.show_batch_status(object(), results, status, card))
    assert len(calls) == 1
    assert calls[0][1] == card
    assert calls[0][2]["edit"] is True
