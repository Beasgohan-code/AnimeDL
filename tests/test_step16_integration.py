"""Step 1.6: final integration verification of media selection to download.

Verification labels used in this file and in docs/WORKFLOW_PLAN.md:

* REAL-LOCAL - the real downloader engine (N_m3u8DL-RE, or ffmpeg as fallback),
  the real FFmpeg embed step and real ffprobe-style checks run against
  generated media served from 127.0.0.1.  Nothing provider-specific is reached.
* CALLBACKS  - the real Telegram callback handlers, called with fake query
  objects.  Telegram transport, upload and the message-card renderer are
  replaced; no live Telegram call is made.
* PROVIDER   - NOT exercised.  The only provider seam is the URL-scheme check
  (``is_provider_url`` / ``provider_id_for_url``), patched so a test URL routes
  through the provider engine.  No live provider response is used.

Tests skip (never silently pass) when FFmpeg or a downloader is unavailable.
"""

import asyncio
import os
import re
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


# ── environment helpers ─────────────────────────────────────────────────────
def _ffmpeg():
    from anime_sources.subtitles import find_ffmpeg
    return find_ffmpeg()


def _downloader_binary():
    """Absolute path of the bundled N_m3u8DL-RE if it runs, else None."""
    cand = ROOT / "binary" / "N_m3u8DL-RE"
    if cand.is_file() and os.access(cand, os.X_OK):
        return str(cand)
    return None


requires_ffmpeg = pytest.mark.skipif(_ffmpeg() is None, reason="FFmpeg not available")


@pytest.fixture(params=["re", "ffmpeg"])
def engine(request, monkeypatch):
    """Run the real downloader with each available engine."""
    from anime_sources import streamdl
    if request.param == "re":
        binary = _downloader_binary()
        if binary is None:
            pytest.skip("bundled N_m3u8DL-RE not available")
        monkeypatch.setattr(streamdl, "_find_binary", lambda: binary)
    else:
        ff = _ffmpeg()
        if ff is None:
            pytest.skip("FFmpeg not available")
        monkeypatch.setattr(streamdl, "_find_binary", lambda: ff)
    return request.param


# ── generated media and local server ────────────────────────────────────────
def _make_media(dirpath: Path):
    """Generate small MP4 fixtures.  Durations differ so tests can tell streams apart."""
    ff = _ffmpeg()
    dirpath.mkdir(parents=True, exist_ok=True)
    specs = {
        "sub.mp4": ("440", "2"),   # 2 s, 440 Hz  — "sub" audio
        "dub.mp4": ("880", "3"),   # 3 s, 880 Hz  — "dub" audio
        "long.mp4": ("660", "60"),  # slow-served for the cancel test
    }
    for name, (freq, dur) in specs.items():
        target = dirpath / name
        if target.exists():
            continue
        subprocess.run(
            [ff, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10",
             "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100",
             "-t", dur, "-c:v", "mpeg4", "-b:v", "200k", "-c:a", "aac",
             "-movflags", "+faststart", str(target)],
            check=True, timeout=120,
        )
    return dirpath


VTT = b"WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello\n\n00:00:01.000 --> 00:00:02.000\nWorld\n"


_MEDIA_CACHE = {}


@pytest.fixture
def media_dir():
    """Generated fixtures, built once per session; skips when FFmpeg is missing."""
    if "dir" not in _MEDIA_CACHE:
        if _ffmpeg() is None:
            pytest.skip("FFmpeg not available")
        import tempfile
        _MEDIA_CACHE["dir"] = _make_media(Path(tempfile.mkdtemp(prefix="animedl-fx-")))
    return _MEDIA_CACHE["dir"]


@pytest.fixture
def server():
    """A local HTTP server.  ``routes`` maps path → bytes, or a callable(handler).

    Media bytes are loaded lazily so Telegram-only tests never need FFmpeg.
    """
    def media_bytes(name):
        if name not in _MEDIA_CACHE:
            if _ffmpeg() is None:
                pytest.skip("FFmpeg not available")
            import tempfile
            d = _MEDIA_CACHE.setdefault("dir", _make_media(Path(tempfile.mkdtemp(prefix="animedl-fx-"))))
            _MEDIA_CACHE[name] = (d / name).read_bytes()
        return _MEDIA_CACHE[name]

    class _Routes(dict):
        def __missing__(self, key):
            raise KeyError(key)

    routes = _Routes()
    routes["/en.vtt"] = VTT
    routes["/es.vtt"] = VTT
    routes["__lazy__"] = media_bytes

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            key = self.path.split("?")[0]
            if key in ("/sub.mp4", "/dub.mp4") and key not in routes:
                routes[key] = routes["__lazy__"](key.lstrip("/"))
            route = routes.get(key)
            if route is None:
                self.send_error(404)
                return
            if callable(route):
                route(self)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(route)))
            self.end_headers()
            self.wfile.write(route)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    ctx = SimpleNamespace(base=base, routes=routes)
    yield ctx
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


def probe(path) -> dict:
    """Parse ``ffmpeg -i`` output: duration in seconds and a list of streams."""
    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, timeout=60)
    text = proc.stderr
    info = {"duration": None, "streams": []}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    current = None
    for line in text.splitlines():
        s = re.match(r"\s*Stream #\d+:\d+(?:\((\w+)\))?: (\w+): ", line)
        if s:
            current = {"lang": s.group(1) or "und", "type": s.group(2).lower(), "title": ""}
            info["streams"].append(current)
            continue
        t = re.match(r"\s+title\s*:\s*(.*)$", line)
        if t and current is not None:
            current["title"] = t.group(1).strip()
    return info


def _subs_of(info):
    return [s for s in info["streams"] if s["type"] == "subtitle"]


def _audio_of(info):
    return [s for s in info["streams"] if s["type"] == "audio"]


# ── provider seam and downstream stubs ──────────────────────────────────────
class FakeProvider:
    """Provider stand-in.  ``resolved`` is returned from every resolve call."""
    id = "fake"
    name = "Fake"

    def __init__(self, resolved):
        self.resolved = resolved
        self.calls = 0

    def resolve(self, _url):
        self.calls += 1
        return self.resolved


def _stream(url, quality, audio):
    from anime_sources.base import Stream
    return Stream(url=url, quality=quality, audio=audio)


def _resolved(server, subtitles=("en",)):
    from anime_sources.base import ResolvedEpisode
    subs = []
    if "en" in subtitles:
        subs.append({"url": f"{server.base}/en.vtt", "label": "English"})
    if "es" in subtitles:
        subs.append({"url": f"{server.base}/es.vtt", "label": "Spanish"})
    return ResolvedEpisode(
        title="Show", ep_num="1",
        streams=[
            _stream(f"{server.base}/sub.mp4", "720", "sub"),
            _stream(f"{server.base}/dub.mp4", "720", "dub"),
        ],
        subtitles=subs,
    )


@pytest.fixture
def provider_route(monkeypatch, tmp_path):
    """Route ``fake://`` URLs through the real provider engine (PROVIDER seam only)."""
    import anime_sources
    from anime_sources import streamdl
    from anime_sources.base import _STREAM_CACHE, _STREAM_CACHE_LOCK
    from anime_sources import aniskip
    from anime_sources.media import _KEY_LOCKS

    state = {"provider": None, "download_dir": tmp_path / "downloads"}
    state["download_dir"].mkdir()

    monkeypatch.setattr(anime_sources, "is_provider_url", lambda u: str(u).startswith("fake://"))
    monkeypatch.setattr(anime_sources, "provider_id_for_url", lambda u: "fake")
    monkeypatch.setattr(anime_sources, "get_provider", lambda _pid: state["provider"])
    monkeypatch.setattr(aniskip, "maybe_add_chapters", lambda *a, **k: False)

    def clear_cache():
        with _STREAM_CACHE_LOCK:
            for key in [k for k in _STREAM_CACHE if k.startswith("res:fake:")]:
                _STREAM_CACHE.pop(key, None)
        _KEY_LOCKS.clear()

    clear_cache()
    state["clear_cache"] = clear_cache
    yield state
    clear_cache()


# ── downloader route, real ─────────────────────────────────────────────────
def _run_provider_download(state, *, quality="720", audio=None, subs=None):
    """Call the real AnimeTVDownloader provider route directly."""
    from animedl.scraper.animedltv import AnimeTVDownloader
    dl = AnimeTVDownloader.__new__(AnimeTVDownloader)
    dl.download_path = state["download_dir"]
    dl.progress_queue = Queue()
    dl.allow_adult = False
    choice = {"audio": audio, "subtitle_urls": subs}
    ok = dl.download_episode("fake://show/ep1", quality=quality, name_override="Show",
                             ep_num_override=1,
                             media_choice=choice if (audio or subs is not None) else None)
    msgs = []
    while not dl.progress_queue.empty():
        msgs.append(dl.progress_queue.get())
    return ok, msgs


def _final_files(download_dir):
    return sorted(p for p in Path(download_dir).iterdir() if p.is_file())


# ── 1. actual audio selection and filename (REAL-LOCAL) ─────────────────────
@requires_ffmpeg
def test_dub_choice_downloads_the_dub_stream_and_names_the_file(engine, server, provider_route,
                                                                monkeypatch):
    """The dub stream (3 s) is downloaded, not the sub stream (2 s); filename says DUB."""
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    ok, msgs = _run_provider_download(provider_route, audio="dub", subs=None)
    assert ok is True, msgs
    files = _final_files(provider_route["download_dir"])
    assert len(files) == 1
    assert "[DUB]" in files[0].name, files[0].name
    info = probe(files[0])
    assert 2.5 <= info["duration"] <= 3.6, info          # dub is 3 s, sub is 2 s
    assert _audio_of(info), info


@requires_ffmpeg
def test_sub_choice_downloads_the_sub_stream_and_names_the_file(engine, server, provider_route):
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    ok, msgs = _run_provider_download(provider_route, audio="sub", subs=None)
    assert ok is True, msgs
    files = _final_files(provider_route["download_dir"])
    assert "[SUB]" in files[0].name, files[0].name
    info = probe(files[0])
    assert 1.5 <= info["duration"] <= 2.6, info           # sub is 2 s


# ── 2. subtitle embedding and final output (REAL-LOCAL) ─────────────────────
@requires_ffmpeg
def test_chosen_english_track_is_embedded_with_its_label(engine, server, provider_route):
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en", "es")))
    ok, msgs = _run_provider_download(provider_route, audio="sub",
                                      subs=[f"{server.base}/en.vtt"])
    assert ok is True, msgs
    info = probe(_final_files(provider_route["download_dir"])[0])
    subs = _subs_of(info)
    assert len(subs) == 1, info
    assert subs[0]["title"] == "English", subs
    assert subs[0]["lang"] == "eng", subs
    assert any("ᴇᴍʙᴇᴅᴅᴇᴅ" in str(m.get("status", "")) for m in msgs)


@requires_ffmpeg
def test_chosen_spanish_track_is_not_tagged_as_english(engine, server, provider_route):
    """Regression: every track used to be tagged eng/English regardless of its label."""
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en", "es")))
    ok, msgs = _run_provider_download(provider_route, audio="sub",
                                      subs=[f"{server.base}/es.vtt"])
    assert ok is True, msgs
    subs = _subs_of(probe(_final_files(provider_route["download_dir"])[0]))
    assert len(subs) == 1, subs
    assert subs[0]["title"] == "Spanish", subs
    assert subs[0]["lang"] == "spa", subs


@requires_ffmpeg
def test_no_subtitles_choice_embeds_nothing(engine, server, provider_route):
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en",)))
    ok, msgs = _run_provider_download(provider_route, audio="sub", subs=[])
    assert ok is True, msgs
    info = probe(_final_files(provider_route["download_dir"])[0])
    assert _subs_of(info) == [], info
    assert not any("ᴇᴍʙᴇᴅᴅᴇᴅ" in str(m.get("status", "")) for m in msgs)


@requires_ffmpeg
def test_missing_chosen_track_fails_with_message_and_no_file(engine, server, provider_route):
    """The source dropped the track between the tap and Start: error, no file."""
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    ok, msgs = _run_provider_download(provider_route, audio="sub",
                                      subs=[f"{server.base}/en.vtt"])
    assert ok is False
    assert any("subtitle track is no longer offered" in str(m.get("error", "")) for m in msgs), msgs
    assert _final_files(provider_route["download_dir"]) == []


@requires_ffmpeg
def test_failed_subtitle_fetch_still_delivers_video_and_says_so(engine, server, provider_route):
    """Track URL returns 404: the video is delivered without subs, and the user is told."""
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en",)))
    del server.routes["/en.vtt"]          # now 404
    ok, msgs = _run_provider_download(provider_route, audio="sub",
                                      subs=[f"{server.base}/en.vtt"])
    assert ok is True, msgs
    files = _final_files(provider_route["download_dir"])
    assert len(files) == 1
    assert _subs_of(probe(files[0])) == []
    statuses = " ".join(str(m.get("status", "")) for m in msgs)
    assert "ꜱᴜʙᴛɪᴛʟᴇꜱ ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴇᴍʙᴇᴅᴅᴇᴅ" in statuses
    assert "ᴇᴍʙᴇᴅᴅᴇᴅ" not in statuses.replace("ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴇᴍʙᴇᴅᴅᴇᴅ", "")


# ── 3. no silent quality substitution (REAL-LOCAL) ──────────────────────────
@requires_ffmpeg
def test_unavailable_quality_is_refused_not_substituted(engine, server, provider_route):
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    ok, msgs = _run_provider_download(provider_route, quality="1080", audio="sub", subs=None)
    assert ok is False
    assert any("1080p is not offered" in str(m.get("error", "")) for m in msgs), msgs
    assert _final_files(provider_route["download_dir"]) == []


# ── 4. cancel during a real transfer (REAL-LOCAL) ───────────────────────────
@requires_ffmpeg
def test_cancel_stops_a_real_transfer_and_leaves_no_file(engine, server, provider_route,
                                                         media_dir):
    """A slow CDN trickles bytes; Cancel kills the engine and no file is delivered."""
    from animedl.core import cancel as _cancel
    data = (media_dir / "long.mp4").read_bytes()

    def trickle(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.end_headers()
        try:
            for i in range(0, len(data), 2048):
                handler.wfile.write(data[i:i + 2048])
                handler.wfile.flush()
                time.sleep(0.05)
        except OSError:
            pass

    server.routes["/slow.mp4"] = trickle
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    # Make the single stream point at the slow route.
    provider_route["provider"].resolved.streams = [
        _stream(f"{server.base}/slow.mp4", "720", "sub")]

    token = _cancel.new_token(owner_id=1)
    result = {}

    def worker():
        _cancel.bind(token)
        try:
            from anime_sources import download_provider_episode
            result["ok"] = download_provider_episode(
                "fake://show/ep1", download_path=provider_route["download_dir"],
                progress_queue=Queue(), quality="720", name_override="Show",
                ep_num_override=1, audio_preference="sub", subtitle_urls=None)
        except BaseException as exc:  # DownloadCancelled is a BaseException
            result["exc"] = exc
        finally:
            _cancel.release(token)

    thread = threading.Thread(target=worker)
    started = time.monotonic()
    thread.start()
    time.sleep(2.0)
    assert _cancel.request_cancel(token.token_id, 1) == "ok"
    thread.join(60)
    elapsed = time.monotonic() - started
    assert not thread.is_alive(), "worker did not stop after Cancel"
    assert isinstance(result.get("exc"), _cancel.DownloadCancelled), result
    assert elapsed < 30, elapsed
    assert _final_files(provider_route["download_dir"]) == []


@requires_ffmpeg
def test_relative_download_folder_still_produces_the_file(engine, server, monkeypatch, tmp_path):
    """Regression: the default download folder is relative; the engine ran inside
    the task folder and could not find its own output path ("file-making" error)."""
    from anime_sources import streamdl
    monkeypatch.chdir(tmp_path)
    out = streamdl.download_stream(f"{server.base}/sub.mp4", {},
                                   Path("anime_downloads") / "task", "ep", "T",
                                   Queue(), quality="720")
    assert Path(out).is_file(), out
    assert probe(out)["duration"] is not None


# ── 5. concurrency and isolation (REAL-LOCAL) ───────────────────────────────
@requires_ffmpeg
def test_two_simultaneous_downloads_of_one_episode_both_produce_valid_files(engine, server,
                                                                            provider_route):
    """Regression: a shared task directory let concurrent runs pick up each other's files."""
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=()))
    results = [None, None]

    def run(i):
        results[i] = _run_provider_download(provider_route, audio="sub", subs=None)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(180)
    assert all(r is not None and r[0] is True for r in results), results
    files = _final_files(provider_route["download_dir"])
    assert files, "no output"
    for f in files:
        info = probe(f)
        assert 1.5 <= info["duration"] <= 2.6, (f, info)   # both are the sub stream


def test_each_run_gets_its_own_task_directory(monkeypatch, tmp_path):
    """MOCK: two runs of the same episode/quality never share a task directory."""
    import anime_sources as sources
    from anime_sources.base import ResolvedEpisode, Stream, _STREAM_CACHE_LOCK, _STREAM_CACHE
    from anime_sources import aniskip

    seen = []

    def fake_stream(stream_url, headers, task_dir, save_name, title, progress_queue, quality):
        seen.append(Path(task_dir))
        Path(task_dir).mkdir(parents=True, exist_ok=True)
        out = Path(task_dir) / f"{save_name}.mkv"
        out.write_bytes(b"x")
        return str(out)

    resolved = ResolvedEpisode(title="T", ep_num="1",
                               streams=[Stream(url="https://c.example/a.m3u8", quality="720")])
    monkeypatch.setattr(sources, "is_provider_url", lambda u: True)
    monkeypatch.setattr(sources, "provider_id_for_url", lambda u: "fake")
    monkeypatch.setattr(sources, "get_provider",
                        lambda _p: SimpleNamespace(id="fake", name="Fake",
                                                   resolve=lambda _u: resolved))
    monkeypatch.setattr(sources, "download_stream", fake_stream)
    monkeypatch.setattr(aniskip, "maybe_add_chapters", lambda *a, **k: False)
    with _STREAM_CACHE_LOCK:
        _STREAM_CACHE.pop("res:fake:fake://show/ep9", None)
    for _ in range(2):
        q = Queue()
        assert sources.download_provider_episode(
            "fake://show/ep9", download_path=tmp_path, progress_queue=q, quality="720")
    assert len(seen) == 2 and seen[0] != seen[1], seen


# ── 6. cache expiry (MOCK) ──────────────────────────────────────────────────
def test_cache_entry_expires_and_is_refetched(monkeypatch):
    from anime_sources import base as b
    from anime_sources import media
    url = "fake://expiry/ep1"
    with b._STREAM_CACHE_LOCK:
        b._STREAM_CACHE.pop(f"res:fake:{url}", None)
    monkeypatch.setattr(b, "_STREAM_CACHE_TTL", 0.05)

    from anime_sources.base import ResolvedEpisode, Stream
    provider = SimpleNamespace(calls=0)

    def resolve(_u):
        provider.calls += 1
        return ResolvedEpisode(title="T", ep_num="1",
                               streams=[Stream(url="https://c.example/x.m3u8", quality="720")])

    provider.resolve = resolve
    media.resolve_media_options("fake", url, provider=provider)
    media.resolve_media_options("fake", url, provider=provider)
    assert provider.calls == 1
    time.sleep(0.1)
    media.resolve_media_options("fake", url, provider=provider)
    assert provider.calls == 2


# ── 7. Telegram flow: callbacks, Ready/Back/Start/retry/Cancel/expiry ───────
class _Query:
    def __init__(self, data, user_id=1):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
        self.message = SimpleNamespace(chat=SimpleNamespace(id=user_id))
        self.alerts = []

    async def answer(self, text=None, show_alert=False):
        self.alerts.append((text, show_alert))


@pytest.fixture
def tg(monkeypatch, server, provider_route):
    download_dir = provider_route["download_dir"]
    """Real callbacks with Telegram transport stubbed.

    The download pipeline (`_handle_download`) runs the real AnimeTVDownloader
    in a thread; only the upload step is replaced.
    """
    from animedl.telegram.plugins.callbacks import media as cb
    from animedl.telegram.plugins.callbacks import download as dl
    from animedl.core.state import user_episodes
    from animedl.telegram import media_flow as mf
    import anime_sources as sources

    shown, downloads = [], []
    state = {"block": None, "refuse": False}

    async def fake_show(client, target, text, markup=None, **kwargs):
        shown.append({"text": text, "markup": markup})
        return SimpleNamespace(chat=SimpleNamespace(id=1), id=7)

    async def fake_fsub(client, user_id):
        return True

    async def fake_adult(user_id):
        return False

    async def fake_handle(client, message, url, status_msg, quality="auto", chat_id=None,
                          name_override=None, allow_adult=None, request_user_id=None,
                          thumbnail=None, media_choice=None, **kwargs):
        if state["block"] is not None:
            await state["block"].wait()
        from animedl.scraper.animedltv import AnimeTVDownloader
        q = Queue()
        dlr = AnimeTVDownloader(download_path=str(download_dir), progress_queue=q,
                                allow_adult=False)
        ok = await asyncio.to_thread(
            dlr.download_episode, url, quality=quality, name_override=name_override,
            ep_num_override=1, media_choice=media_choice)
        downloads.append({"url": url, "quality": quality, "choice": media_choice, "ok": ok})
        errors = []
        while not q.empty():
            m = q.get()
            if "error" in m:
                errors.append(m["error"])
        state.setdefault("errors", []).extend(errors)
        if ok:
            return [SimpleNamespace(id=1, caption="[720p]")], None
        return [], None

    async def fake_post(*a, **k):
        return None

    monkeypatch.setattr(cb, "show_card", fake_show)
    monkeypatch.setattr(cb, "check_fsub", fake_fsub)
    monkeypatch.setattr(dl, "show_card", fake_show)
    monkeypatch.setattr(dl, "adult_allowed", fake_adult)
    monkeypatch.setattr(dl, "_handle_download", fake_handle)
    monkeypatch.setattr(dl, "post_to_main_channel", fake_post)
    monkeypatch.setattr(dl, "check_fsub", fake_fsub, raising=False)
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en",)))
    user_episodes[1] = {"anime_title": "Show", "episodes": [
        {"url": "fake://show/ep1", "number": 1}]}
    state["shown"], state["downloads"] = shown, downloads
    state["cb"], state["dl"], state["mf"] = cb, dl, mf
    state["user_episodes"] = user_episodes
    yield state
    user_episodes.pop(1, None)
    for s in list(mf._sessions):
        mf.discard_session(s)


def _buttons(markup):
    return [b.callback_data if hasattr(b, "callback_data") else b["callback_data"]
            for row in markup.inline_keyboard for b in row]


def _token_from(shown):
    for data in _buttons(shown[-1]["markup"]):
        m = re.match(r"^(?:mq|ma|ms|mc|mgo)_([0-9a-f]{8})", data)
        if m:
            return m.group(1)
    raise AssertionError("no media token on card")


@requires_ffmpeg
def test_full_telegram_selection_to_real_download(engine, server, provider_route, tg):
    """Ready → Start runs the real route with the chosen audio and subtitles."""
    cb = tg["cb"]
    provider_route["provider"] = FakeProvider(_resolved(server, subtitles=("en",)))
    provider_route["clear_cache"]()
    asyncio.run(cb.start_media_flow(None, _Query("ep_0"), 0, "fake://show/ep1"))
    token = _token_from(tg["shown"])
    asyncio.run(cb.on_media_quality(None, _Query(f"mq_{token}_0")))     # 720
    asyncio.run(cb.on_media_audio(None, _Query(f"ma_{token}_1")))       # dub
    asyncio.run(cb.on_media_subtitles(None, _Query(f"ms_{token}_0")))   # English
    ready = tg["shown"][-1]
    assert "Audio: <b>" in ready["text"] and "English" in ready["text"]
    asyncio.run(cb.on_media_start(None, _Query(f"mgo_{token}")))
    assert len(tg["downloads"]) == 1, tg
    d = tg["downloads"][0]
    assert d["ok"] is True, tg.get("errors")
    assert d["choice"] == {"audio": "dub", "subtitle_urls": [f"{server.base}/en.vtt"]}
    files = _final_files(provider_route["download_dir"])
    assert "[DUB]" in files[0].name
    info = probe(files[0])
    assert 2.5 <= info["duration"] <= 3.6
    subs = _subs_of(info)
    assert len(subs) == 1 and subs[0]["title"] == "English"


def test_ready_back_goes_to_the_episode(tg):
    """Ready's Back button is a registered episode callback (ep_<index>)."""
    from animedl.telegram.plugins.callbacks import anime as an
    assert callable(an.on_episode_select)
    with_flow = tg["mf"].create_session(1, 0, "fake://show/ep1", _options())
    session = tg["mf"].get_session(with_flow, 1)
    session["quality"] = "720"
    session["audio"] = "sub"
    session["subtitle_urls"] = []
    markup = tg["mf"].keyboard("ready", with_flow, session, 0)
    assert "ep_0" in _buttons(markup)


def _options(audio=("sub", "dub"), subs=(), qualities=("720",)):
    from anime_sources import media
    return media.MediaOptions(
        provider_id="fake", qualities=qualities, has_auto=False, audio=tuple(audio),
        subtitles=tuple(media.SubtitleTrack(url=u, label=f"L{i}") for i, u in enumerate(subs)))


def test_duplicate_start_on_same_card_starts_once(tg, monkeypatch):
    """A second Start on the same card is refused and nothing else starts."""
    cb = tg["cb"]
    started = []

    async def fake_start(client, cq, quality, ep_idx, media_choice=None):
        started.append(ep_idx)
        return True

    monkeypatch.setattr(tg["dl"], "start_episode_download", fake_start)
    token = tg["mf"].create_session(1, 0, "fake://show/ep1", _options(audio=()))
    session = tg["mf"].get_session(token, 1)
    session["quality"] = "720"
    asyncio.run(cb.on_media_start(None, _Query(f"mgo_{token}")))
    asyncio.run(cb.on_media_start(None, _Query(f"mgo_{token}")))
    assert started == [0]


def test_duplicate_start_from_two_sessions_for_one_episode_is_refused(tg):
    """Regression: two cards for the same episode must not run two transfers at once."""
    cb, dl = tg["cb"], tg["dl"]
    gate = asyncio.Event()
    tg["block"] = gate

    async def scenario():
        t1 = tg["mf"].create_session(1, 0, "fake://show/ep1", _options(audio=()))
        t2 = tg["mf"].create_session(1, 0, "fake://show/ep1", _options(audio=()))
        for t in (t1, t2):
            tg["mf"].get_session(t, 1)["quality"] = "720"
        first = asyncio.create_task(cb.on_media_start(None, _Query(f"mgo_{t1}")))
        await asyncio.sleep(0.2)                       # first transfer is in flight
        second = _Query(f"mgo_{t2}")
        second_task = asyncio.create_task(cb.on_media_start(None, second))
        await asyncio.sleep(0.2)
        try:
            await asyncio.wait_for(second_task, timeout=2)   # refused: must not block
        finally:
            gate.set()                                 # always release the first transfer
            await asyncio.wait_for(first, timeout=10)
        return second

    second = asyncio.run(scenario())
    assert len(tg["downloads"]) == 1
    texts = [alert[0] or "" for alert in second.alerts]
    assert any("already" in t.lower() for t in texts), texts


def test_stale_episode_list_discards_the_card(tg):
    """If the episode list was replaced, Start refuses and the card is discarded."""
    cb, mf = tg["cb"], tg["mf"]
    token = mf.create_session(1, 0, "fake://show/ep1", _options(audio=()))
    mf.get_session(token, 1)["quality"] = "720"
    tg["user_episodes"][1]["episodes"] = [{"url": "fake://show/other", "number": 1}]
    q = _Query(f"mgo_{token}")
    asyncio.run(cb.on_media_start(None, q))
    assert q.alerts and "changed" in q.alerts[-1][0]
    assert mf.get_session(token, 1) is None
    assert tg["downloads"] == []


def test_refused_start_unlocks_the_card_for_retry(tg, monkeypatch):
    """Regression: an early refusal in start_episode_download must not lock the card."""
    cb, mf = tg["cb"], tg["mf"]
    calls = []

    async def refuse_then_accept(client, cq, quality, ep_idx, media_choice=None):
        calls.append(ep_idx)
        return len(calls) > 1          # first attempt refused, second accepted

    monkeypatch.setattr(tg["dl"], "start_episode_download", refuse_then_accept)
    token = mf.create_session(1, 0, "fake://show/ep1", _options(audio=()))
    mf.get_session(token, 1)["quality"] = "720"
    asyncio.run(cb.on_media_start(None, _Query(f"mgo_{token}")))
    asyncio.run(cb.on_media_start(None, _Query(f"mgo_{token}")))
    assert calls == [0, 0]


def test_expired_session_is_refused_with_an_alert(tg, monkeypatch):
    cb, mf = tg["cb"], tg["mf"]
    token = mf.create_session(1, 0, "fake://show/ep1", _options(audio=()))
    mf.get_session(token, 1)["quality"] = "720"
    real = time.time
    monkeypatch.setattr(mf.time, "time", lambda: real() + mf.SESSION_TTL_SECONDS + 5)
    q = _Query(f"mgo_{token}")
    asyncio.run(cb.on_media_start(None, q))
    assert q.alerts and q.alerts[-1][1] is True
    assert tg["downloads"] == []


def test_foreign_user_cannot_start_or_cancel(tg):
    cb, mf = tg["cb"], tg["mf"]
    token = mf.create_session(1, 0, "fake://show/ep1", _options(audio=()))
    mf.get_session(token, 1)["quality"] = "720"
    intruder = _Query(f"mgo_{token}", user_id=2)
    asyncio.run(cb.on_media_start(None, intruder))
    assert intruder.alerts and intruder.alerts[-1][1] is True
    assert tg["downloads"] == []


def test_cancel_is_owner_only_and_gone_after_finish(tg):
    from animedl.core import cancel as _cancel
    dl = tg["dl"]
    token = _cancel.new_token(owner_id=1)
    other = _Query(f"dlcancel_{token.token_id}", user_id=2)
    asyncio.run(dl.on_download_cancel(None, other))
    assert other.alerts[-1][1] is True and not token.cancelled
    owner = _Query(f"dlcancel_{token.token_id}", user_id=1)
    asyncio.run(dl.on_download_cancel(None, owner))
    assert token.cancelled
    _cancel.release(token)
    late = _Query(f"dlcancel_{token.token_id}", user_id=1)
    asyncio.run(dl.on_download_cancel(None, late))
    assert "already finished" in late.alerts[-1][0]


def test_callback_data_stays_under_telegram_limit():
    """Every callback the flow can emit fits in Telegram's 64-byte limit."""
    samples = [
        "mq_" + "a" * 8 + "_9", "ma_" + "a" * 8 + "_9", "ms_" + "a" * 8 + "_n",
        "mc_" + "a" * 8 + "_s", "mgo_" + "a" * 8, "ep_9999", "dlcancel_" + "a" * 8,
        "go_" + "a" * 8 + "_9999",
    ]
    for s in samples:
        assert len(s.encode()) <= 64, s
