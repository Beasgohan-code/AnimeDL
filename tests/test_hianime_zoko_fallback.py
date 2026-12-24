"""HiAnime resolve when the server list has no ZokoAnime entry.

Regression: the episode listed only non-ZokoAnime servers, and resolve raised
"no ZokoAnime server available" without trying the MegaPlay route on the same
episode id.  Test kind: MOCK (listing and MegaPlay responses are fixtures; no
live hianime or megaplay request is made).
"""

import pytest

from anime_sources import hianime as hi
from anime_sources.base import SourceError

LISTING = '<div class="ep-item" data-number="1" data-id="555"></div>'


def _servers(*entries):
    """Build a servers payload in the shape resolve() parses."""
    parts = []
    for name, kind in entries:
        parts.append(f'server-item data-type="{kind}" data-server-name="{name}" data-hash="aHR0cHM6Ly96ZWtvLmV4YW1wbGUv"')
    return "".join(parts)


@pytest.fixture
def source(monkeypatch):
    src = hi.HianimeSource.__new__(hi.HianimeSource)
    calls = {"megaplay": []}

    def fake_fetch(path, headers=None):
        if "/episode/list/" in path:
            return LISTING
        if "/episode/servers" in path:
            return fake_fetch.servers
        raise AssertionError(path)

    fake_fetch.servers = _servers(("HD-1", "sub"), ("HD-2", "dub"))
    src._fetch = fake_fetch
    src._get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("ZokoAnime must not be fetched"))
    src.calls = calls
    src.fake_fetch = fake_fetch

    from anime_sources import megacloud

    def fake_megaplay(ep_id, mode="sub"):
        calls["megaplay"].append((ep_id, mode))
        return fake_megaplay.result

    fake_megaplay.result = {"file": "https://cdn.example/megaplay-sub.m3u8",
                            "tracks": [{"kind": "captions", "file": "https://cdn.example/en.vtt"}]}
    monkeypatch.setattr(megacloud, "megaplay_fallback", fake_megaplay)
    src.fake_megaplay = fake_megaplay
    return src


def test_missing_zoko_uses_megaplay_for_the_requested_mode(source):
    """MOCK: no ZokoAnime listed → MegaPlay on the same episode id, not a dead end."""
    url = "https://hianime.at/watch/ane-wa-yanmama-junyuu-chuu-2795?ep=1"
    ep = source.resolve(url, mode="sub")
    assert source.calls["megaplay"] == [("555", "sub")]
    assert [s["url"] for s in ep.streams] == ["https://cdn.example/megaplay-sub.m3u8"]
    assert ep.subtitles == ["https://cdn.example/en.vtt"]


def test_missing_zoko_for_sub_falls_back_to_dub_on_megaplay(source, monkeypatch):
    """MOCK: MegaPlay has no sub stream → the dub stream is used and the mode follows it."""
    def sub_missing(ep_id, mode="sub"):
        source.calls["megaplay"].append((ep_id, mode))
        if mode == "sub":
            return None
        return {"file": "https://cdn.example/megaplay-dub.m3u8", "tracks": []}

    import anime_sources.megacloud as mc
    monkeypatch.setattr(mc, "megaplay_fallback", sub_missing)
    url = "https://hianime.at/watch/x-2795?ep=1"
    ep = source.resolve(url, mode="sub")
    assert source.calls["megaplay"] == [("555", "sub"), ("555", "dub")]
    assert ep.streams[0]["url"].endswith("megaplay-dub.m3u8")


def test_no_stream_anywhere_names_the_servers_not_a_generic_note(source):
    """MOCK: nothing usable → an error that lists the server names offered (no hashes)."""
    source.fake_megaplay.result = None
    with pytest.raises(SourceError) as info:
        source.resolve("https://hianime.at/watch/x-2795?ep=1", mode="sub")
    message = str(info.value)
    assert "HD-1" in message and "HD-2" in message
    assert "aHR0" not in message
    assert "no ZokoAnime server available" not in message
