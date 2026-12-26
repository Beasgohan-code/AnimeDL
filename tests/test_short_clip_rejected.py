"""A short clip (an ad or intro) is not delivered as the episode.

Regression: AnimeHeaven's gate page lists a short promo video; the engine took
the first media URL, downloaded a 14-second clip and reported success.
Now a finished file shorter than MIN_EPISODE_SECONDS is rejected and the next
candidate is tried. Unknown durations (probe failed) are accepted.

MOCK: the downloader and ffprobe are stubbed; no network, no real media.
"""

import queue

import anime_sources as engine
import anime_sources.base as base
from anime_sources.base import ResolvedEpisode


class _Provider:
    id = "hianime"
    name = "Hianime"

    def resolve(self, _url):
        return ResolvedEpisode(title="Show", ep_num="1", streams=[
            {"quality": "720p", "url": "https://cdn.invalid/promo.mp4"},
            {"quality": "720p", "url": "https://cdn.invalid/episode.m3u8"},
        ])


def _setup(monkeypatch, tmp_path, durations):
    seen = []

    def fake_download(**kwargs):
        seen.append(kwargs["stream_url"])
        output = tmp_path / f"{kwargs['save_name']}.mkv"
        output.write_text(kwargs["stream_url"])  # the file remembers which stream it is
        return str(output)

    monkeypatch.setattr(engine, "get_provider", lambda _p: _Provider())
    monkeypatch.setattr(base, "cached_streams", lambda _k, fetch, *a: fetch(*a))
    monkeypatch.setattr(engine, "download_stream", fake_download)
    monkeypatch.setattr(engine, "_probe_duration",
                        lambda path: durations.get(open(path).read(), 0))
    engine._SOURCE_BREAKER.clear()
    return seen


def _run(tmp_path):
    q = queue.Queue()
    ok = engine.download_provider_episode(
        "hianime://show?ep=1", tmp_path, q, quality="720p")
    msgs = []
    while not q.empty():
        msgs.append(q.get_nowait())
    return ok, msgs


def test_ad_clip_is_skipped_for_the_episode(monkeypatch, tmp_path):
    seen = _setup(monkeypatch, tmp_path, {"https://cdn.invalid/promo.mp4": 14,
                                 "https://cdn.invalid/episode.m3u8": 1420})
    ok, msgs = _run(tmp_path)
    assert ok
    finished = [m for m in msgs if m.get("finished")]
    assert finished and not any(m.get("error") for m in msgs)
    assert seen[0].endswith("promo.mp4") and seen[-1].endswith("episode.m3u8")


def test_only_a_short_clip_is_an_error_not_a_delivery(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {"https://cdn.invalid/promo.mp4": 14,
                                 "https://cdn.invalid/episode.m3u8": 14})
    ok, msgs = _run(tmp_path)
    assert not ok
    assert not any(m.get("finished") for m in msgs)
    assert any("short clip" in str(m.get("error", "")) for m in msgs)


def test_unknown_duration_is_accepted(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, {})  # probe could not read the length
    ok, msgs = _run(tmp_path)
    assert ok and any(m.get("finished") for m in msgs)
