"""The N_m3u8DL-RE binary is found wherever the bot is started from.

The binary lives at <repo>/binary/. Lookups used to be relative to the working
directory, so a bot started from another folder silently failed every download.
MOCK: no network, no provider.
"""

import pathlib

from animedl.scraper import base

REPO_BINARY = pathlib.Path(base.__file__).resolve().parents[2] / "binary" / "N_m3u8DL-RE"


def test_binary_is_found_when_started_from_another_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(base, "_binary_cache", None)
    found = base.get_binary_path()
    assert found is not None and found.is_file()
    assert found.resolve() == REPO_BINARY.resolve()


def test_legacy_downloader_uses_the_same_binary_lookup(tmp_path, monkeypatch):
    from animedl.scraper import animedltv, animetsu
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(base, "_binary_cache", None)
    expected = base.get_binary_path()
    assert animedltv.LegacyAnimeTVDownloader._get_binary_path(object()) == expected
    assert animetsu.AnimetsuScraper._get_binary_path(object()) == expected

