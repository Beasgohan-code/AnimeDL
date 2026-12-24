"""Step 1.5: media-selection reliability (cache, concurrency, strict downloads).

Test kinds, stated per test:
* MOCK  - provider and downloader are replaced by fakes.  Proves our code's
  reaction to a given response; says nothing about real providers.
* Live provider behaviour, Telegram delivery and FFmpeg are NOT tested here.
"""

import threading
import time
from pathlib import Path
from queue import Queue

import pytest

from anime_sources import media
from anime_sources import base as base_mod
from anime_sources.base import ResolvedEpisode, Stream


class _Provider:
    """MOCK provider: counts resolve calls; can be slowed or failed."""

    def __init__(self, result=None, error=None, delay=0.0):
        self.result = result
        self.error = error
        self.delay = delay
        self.calls = 0
        self._lock = threading.Lock()

    def resolve(self, url):
        with self._lock:
            self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


def _result(url, qualities=("720",)):
    return ResolvedEpisode(title="T", ep_num="1", streams=[
        Stream(url=f"https://cdn.example/{q}-{abs(hash(url)) % 10**6}.m3u8",
               quality=q, audio="sub") for q in qualities])


def _clear(url, provider_id="fake"):
    with base_mod._STREAM_CACHE_LOCK:
        base_mod._STREAM_CACHE.pop(f"res:{provider_id}:{url}", None)


# ── concurrency (MOCK) ──────────────────────────────────────────────────────
def test_concurrent_taps_on_one_episode_make_one_provider_call():
    """MOCK: two simultaneous resolves of one episode share a single call."""
    url = "https://fake.example/race-ep1"
    _clear(url)
    provider = _Provider(result=_result(url), delay=0.3)
    out, errs = [], []

    def tap():
        try:
            out.append(media.resolve_media_options("fake", url, provider=provider))
        except Exception as exc:  # pragma: no cover - surfaced by the assert
            errs.append(exc)

    threads = [threading.Thread(target=tap) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert errs == []
    assert len(out) == 4
    assert provider.calls == 1
    assert all(o.qualities == ("720",) for o in out)


def test_concurrent_resolves_of_different_episodes_do_not_block_each_other():
    """MOCK: the per-key lock is not global; distinct episodes run in parallel."""
    urls = [f"https://fake.example/par-ep{i}" for i in range(3)]
    for u in urls:
        _clear(u)
    providers = [_Provider(result=_result(u), delay=0.3) for u in urls]
    started = time.monotonic()
    threads = [threading.Thread(target=media.resolve_media_options,
                                args=("fake", u), kwargs={"provider": p})
               for u, p in zip(urls, providers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    elapsed = time.monotonic() - started
    assert all(p.calls == 1 for p in providers)
    assert elapsed < 0.3 * 3  # serial execution would take ~0.9 s


def test_failed_concurrent_resolve_is_retried_by_the_next_caller():
    """MOCK: a failure is not cached, so a later caller gets a fresh attempt."""
    url = "https://fake.example/race-fail-ep2"
    _clear(url)
    provider = _Provider(error=RuntimeError("cdn timeout"), delay=0.1)
    with pytest.raises(media.MediaUnavailable, match="cdn timeout"):
        media.resolve_media_options("fake", url, provider=provider)
    provider.error = None
    provider.result = _result(url)
    assert media.resolve_media_options("fake", url, provider=provider).qualities == ("720",)
    assert provider.calls == 2


def test_key_locks_are_released_after_use():
    """MOCK: the lock table does not grow with every episode resolved."""
    url = "https://fake.example/lock-ep3"
    _clear(url)
    media.resolve_media_options("fake", url, provider=_Provider(result=_result(url)))
    assert f"res:fake:{url}" not in media._KEY_LOCKS


# ── cache isolation (MOCK) ──────────────────────────────────────────────────
def test_cache_is_isolated_per_episode_and_per_provider():
    """MOCK: episode A's cached streams never answer for episode B or provider B."""
    a = "https://fake.example/iso-a"
    b = "https://fake.example/iso-b"
    _clear(a)
    _clear(b)
    _clear(a, "other")
    pa = _Provider(result=_result(a, ("720",)))
    pb = _Provider(result=_result(b, ("1080",)))
    assert media.resolve_media_options("fake", a, provider=pa).qualities == ("720",)
    assert media.resolve_media_options("fake", b, provider=pb).qualities == ("1080",)
    # Same URL under another provider id is a separate cache key.
    other = _Provider(result=_result(a, ("480",)))
    assert media.resolve_media_options("other", a, provider=other).qualities == ("480",)
    assert other.calls == 1


# ── strict download path (MOCK downloader) ──────────────────────────────────
def _run_download(monkeypatch, tmp_path, *, streams, subtitles=(), quality="720",
                  audio_preference=None, subtitle_urls=None, embed_ok=True):
    import anime_sources as sources
    from anime_sources import aniskip

    url = f"https://fake.example/strict-{len(streams)}-{quality}-{subtitle_urls}"
    _clear(url)
    resolved = ResolvedEpisode(title="Show", ep_num="5", streams=list(streams),
                               subtitles=list(subtitles))

    class Provider:
        id = "fake"
        name = "Fake"

        def resolve(self, _url):
            return resolved

    calls = []

    def fake_download_stream(stream_url, headers, task_dir, save_name, title,
                             progress_queue, quality):
        calls.append({"url": stream_url, "quality": quality})
        Path(task_dir).mkdir(parents=True, exist_ok=True)
        out = Path(task_dir) / f"{save_name}.mp4"
        out.write_bytes(b"x")
        return str(out)

    monkeypatch.setattr(sources, "provider_id_for_url", lambda _u: "fake")
    monkeypatch.setattr(sources, "get_provider", lambda _p: Provider())
    monkeypatch.setattr(sources, "download_stream", fake_download_stream)
    monkeypatch.setattr(aniskip, "maybe_add_chapters", lambda *a, **k: False)
    import anime_sources.subtitles as subs
    monkeypatch.setattr(subs, "embed_subtitles", lambda *a, **k: embed_ok)

    q = Queue()
    ok = sources.download_provider_episode(
        url, download_path=tmp_path, progress_queue=q, quality=quality,
        audio_preference=audio_preference, subtitle_urls=subtitle_urls)
    msgs = []
    while not q.empty():
        msgs.append(q.get())
    return ok, msgs, calls


def test_strict_quality_never_falls_back_to_another_height(monkeypatch, tmp_path):
    """MOCK: an explicit 720p choice with only 480p offered fails; no 480p download."""
    ok, msgs, calls = _run_download(
        monkeypatch, tmp_path,
        streams=[Stream(url="https://cdn.example/480.m3u8", quality="480", audio="sub")],
        quality="720", audio_preference="sub")
    assert ok is False and calls == []
    assert any("720p is not offered" in str(m.get("error", "")) for m in msgs)


def test_non_strict_quality_request_still_uses_nearest_stream(monkeypatch, tmp_path):
    """MOCK: the legacy path (no media choice) keeps its nearest-quality fallback."""
    ok, _, calls = _run_download(
        monkeypatch, tmp_path,
        streams=[Stream(url="https://cdn.example/480.m3u8", quality="480")],
        quality="720")
    assert ok is True and calls and calls[0]["url"].endswith("480.m3u8")


def test_missing_chosen_subtitle_track_is_an_error_not_a_silent_drop(monkeypatch, tmp_path):
    """MOCK: a chosen subtitle the source no longer offers stops the download."""
    ok, msgs, calls = _run_download(
        monkeypatch, tmp_path,
        streams=[Stream(url="https://cdn.example/720.m3u8", quality="720", audio="sub")],
        subtitles=[{"url": "https://cdn.example/en.vtt", "label": "English"}],
        subtitle_urls=("https://cdn.example/gone.vtt",))
    assert ok is False and calls == []
    assert any("subtitle track is no longer offered" in str(m.get("error", "")) for m in msgs)


def test_subtitle_embed_failure_is_reported_and_download_still_finishes(monkeypatch, tmp_path):
    """MOCK: a failed embed is announced honestly; the file is still delivered."""
    ok, msgs, calls = _run_download(
        monkeypatch, tmp_path,
        streams=[Stream(url="https://cdn.example/720.m3u8", quality="720", audio="sub")],
        subtitles=[{"url": "https://cdn.example/en.vtt", "label": "English"}],
        subtitle_urls=("https://cdn.example/en.vtt",), embed_ok=False)
    assert ok is True and calls
    statuses = " ".join(str(m.get("status", "")) for m in msgs)
    assert "ꜱᴜʙᴛɪᴛʟᴇꜱ ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴇᴍʙᴇᴅᴅᴇᴅ" in statuses
    assert "ᴇᴍʙᴇᴅᴅᴇᴅ (ᴇɴɢ)" not in statuses  # no false success claim
    assert any(m.get("finished") for m in msgs)


def test_filename_carries_the_real_audio_label(monkeypatch, tmp_path):
    """MOCK: a dub download is named DUB, not the old hard-coded JP."""
    ok, msgs, _ = _run_download(
        monkeypatch, tmp_path,
        streams=[Stream(url="https://cdn.example/720.m3u8", quality="720", audio="dub")],
        audio_preference="dub")
    assert ok is True
    finished = [m for m in msgs if m.get("finished")][0]
    assert "DUB" in Path(finished["filename"]).name
