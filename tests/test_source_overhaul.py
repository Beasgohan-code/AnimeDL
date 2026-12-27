"""Regression coverage for the live-audited source catalog and engine polish."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]

NEW_SITES = {
    "animekaizoku": False,
    "anikotocz": False,
    "monoschinos": False,
    "animeav1": False,
    "tioanime": False,
    "animesdigital": False,
    "animexin": False,
    "donghuastream": False,
    "hentaisea": True,
    "hstreamtv": True,
    "hmoon": True,
    "hhd": True,
    "hanimetv": True,
    "hvideotv": True,
}


def test_new_sites_have_dedicated_modules_and_are_registered():
    from animedl.scraper import anime_sites, catalog, sites

    assert len(sites.MODULES) >= 141
    files = {"hstreamtv": "hentaistream", "hmoon": "hentaimoon", "hhd": "hentaihd",
             "hanimetv": "hentaianimetv", "hvideotv": "hentaivideotv"}
    for key, adult in NEW_SITES.items():
        module = ROOT / "animedl" / "scraper" / "sites" / f"site_{files.get(key, key)}.py"
        assert module.is_file(), key
        source = module.read_text(encoding="utf8")
        assert "def search" in source and "def series" in source and "def sources" in source
        assert "_generic_site" not in source, f"{key} must not be a generic copy"
        site = anime_sites.SITES[key]
        assert site.adult is adult
        assert site.enabled is True
        assert site.search and site.series and site.sources

    rows = {row["key"]: row for row in catalog.source_rows(include_adult=True)}
    for key, adult in NEW_SITES.items():
        assert key in rows
        assert rows[key]["adult"] is adult
        assert rows[key]["enabled"] is True


def test_dead_sources_are_registered_but_disabled_and_skipped():
    from animedl.scraper import anime_sites, catalog

    assert len(anime_sites.DEAD_SOURCES) >= 40
    rows = {row["key"]: row for row in catalog.source_rows(include_adult=True)}
    disabled = [row for row in rows.values() if row["disabled"]]
    assert len(disabled) >= 40
    for key in anime_sites.DEAD_SOURCES:
        if key in anime_sites.SITES:
            assert anime_sites.SITES[key].enabled is False
            assert rows[key]["disabled"] is True
            assert rows[key]["status"] == "disabled"
            assert rows[key]["disabled_reason"]

    health = catalog.source_health()
    assert health["total"] == len(rows)
    assert health["enabled"] + health["disabled"] == health["total"]
    assert health["disabled"] >= 40
    assert health["enabled"] >= 90
    assert health["adult"] >= 45


def test_search_all_never_queries_a_disabled_source():
    from animedl.scraper import anime_sites, catalog

    called = []

    def make_site(key, enabled):
        def search(query):
            called.append(key)
            return [{"id": f"{key}:1", "title": "Naruto", "url": "https://example.test/1"}]
        return anime_sites.Site(key=key, name=key.title(), adult=False, search=search,
                                series=lambda raw: None, sources=lambda url, h="": [],
                                enabled=enabled,
                                disabled_reason="" if enabled else "dead")

    fake = {"demo_on": make_site("demo_on", True), "demo_off": make_site("demo_off", False)}
    with patch.dict(anime_sites.SITES, fake, clear=True):
        rows = asyncio.run(catalog.search_all("naruto", keys=["demo_on", "demo_off"], deadline=3))
    assert called == ["demo_on"]
    assert [row["id"] for row in rows] == ["demo_on:1"]

    # Explicitly asking for a disabled source returns an error batch, not rows.
    with patch.dict(anime_sites.SITES, fake, clear=True):
        batch = asyncio.run(catalog.search_site("demo_off", "naruto"))
    assert list(batch) == []
    assert "disabled" in (batch.error or "")


def test_search_and_series_results_are_ttl_cached_and_clearable():
    from animedl.scraper import anime_sites, catalog

    calls = {"search": 0, "series": 0}

    def search(query):
        calls["search"] += 1
        return [{"id": "demo_cache:1", "title": "Cached Show", "url": "https://example.test/1"}]

    def series(raw):
        calls["series"] += 1
        return {"title": "Cached Show", "episodes": [{"num": 1, "url": "https://example.test/1"}]}

    site = anime_sites.Site(key="demo_cache", name="Demo Cache", adult=False,
                            search=search, series=series, sources=lambda url, h="": [])
    catalog.clear_caches()
    anime_sites.clear_cache()
    try:
        with patch.dict(anime_sites.SITES, {"demo_cache": site}, clear=True):
            first = asyncio.run(catalog.search_site("demo_cache", "cached"))
            second = asyncio.run(catalog.search_site("demo_cache", "cached"))
            assert calls["search"] == 1
            assert [r["id"] for r in first] == [r["id"] for r in second] == ["demo_cache:1"]
            catalog.clear_caches()
            asyncio.run(catalog.search_site("demo_cache", "cached"))
            assert calls["search"] == 2

            one = asyncio.run(anime_sites.series_for("demo_cache:1"))
            two = asyncio.run(anime_sites.series_for("demo_cache:1"))
            assert calls["series"] == 1
            assert one == two
            anime_sites.clear_cache()
            asyncio.run(anime_sites.series_for("demo_cache:1"))
            assert calls["series"] == 2
    finally:
        catalog.clear_caches()
        anime_sites.clear_cache()


def test_http_request_retries_transient_status_and_backoff():
    from animedl.scraper import anime_sites

    responses = [
        SimpleNamespace(status_code=503, headers={}),
        SimpleNamespace(status_code=200, headers={}, text="ok"),
    ]

    class FakeSession:
        def __init__(self):
            self.calls = 0

        def request(self, method, url, **kwargs):
            self.calls += 1
            return responses.pop(0)

    session = FakeSession()
    with patch.object(anime_sites, "_session", return_value=session), patch.object(
        anime_sites.time, "sleep", return_value=None
    ) as sleep:
        result = anime_sites._request("GET", "https://example.test/", _attempts=2)
    assert result.status_code == 200
    assert session.calls == 2
    assert sleep.call_count == 1


def test_stream_ranking_prefers_hls_quality_and_drops_ads_and_duplicates():
    from animedl.scraper import catalog

    urls = [
        "https://cdn.example/embed/player?id=1",
        "https://adsterra.example/1080.mp4",
        "https://cdn.example/720.mp4",
        "https://cdn.example/1080.mp4",
        "https://cdn.example/1080.mp4",
        "https://cdn.example/master_1080.m3u8",
        "https://cdn.example/360.mp4",
        "not-a-url",
    ]
    ranked = catalog.rank_streams(urls)
    assert ranked[0] == "https://cdn.example/master_1080.m3u8"
    assert ranked[1] == "https://cdn.example/1080.mp4"
    assert ranked[2] == "https://cdn.example/720.mp4"
    assert ranked[-1] == "https://cdn.example/embed/player?id=1"
    assert len(ranked) == len(set(ranked))
    assert all("adsterra" not in url for url in ranked)
    assert catalog.stream_quality("https://cdn.example/master_1080.m3u8") == "1080"


def test_public_result_exposes_metadata_and_https_cover_only():
    from animedl.webapp import routes

    row = {
        "id": "animekaizoku:1", "title": "Test", "source": "AnimeKaizoku",
        "type": "TV", "cover": "http://insecure.example/c.jpg", "provider": "animekaizoku",
        "year": 2024, "rating": "8.2", "status": "Ongoing", "episode_count": 12,
        "description": "A description", "genres": ["Action", "Adventure"], "adult": False,
    }
    out = routes._public_result(row)
    assert out["year"] == "2024" and out["rating"] == "8.2"
    assert out["episode_count"] == "12"
    assert out["genres"] == ["Action", "Adventure"]
    assert out["cover"] == ""  # non-https images are dropped
    row["cover"] = "https://secure.example/c.jpg"
    assert routes._public_result(row)["cover"] == "https://secure.example/c.jpg"


def test_console_inventory_marks_disabled_and_probe_skips_it():
    import console_features
    from animedl.scraper import anime_sites

    items = console_features.build_source_inventory({})
    disabled = [item for item in items if item.get("disabled")]
    assert disabled, "dead sources must be visible as disabled in the console inventory"
    assert all(item["enabled"] is False and item["disabled_reason"] for item in disabled)
    assert all(item["state"] in {"unknown", "restricted", "good", "shaky", "down"} for item in items)

    with patch("anime_sources.base.get_provider", side_effect=AssertionError("must not probe")):
        result = console_features.probe_source(disabled[0])
    assert result["probe"] == "skipped"
    assert result["probed"] is False
    assert "disabled" in result["note"]
