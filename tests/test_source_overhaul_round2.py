"""Round 2 coverage: new dedicated scrapers, re-enabled anipm and engine polish."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]

NEW_KEYS = {
    "anichin": ("site_anichin.py", False, "https://anichin.co"),
    "animekhor": ("site_animekhor.py", False, "https://animekhor.org"),
    "anime4i": ("site_anime4i.py", False, "https://anime4i.com"),
    "donghuafun": ("site_donghuafun.py", False, "https://donghuafun.com"),
    "hianime_io": ("site_hianime_io.py", False, "https://hianime.io"),
    "animeflv_at": ("site_animeflv_at.py", False, "https://animeflv.at"),
    "hentaipulse": ("site_hentaipulse.py", True, "https://hentaipulse.com"),
}

UPGRADED_KEYS = {
    "hgasm": ("site_hgasm.py", True, "https://hentaigasm.com"),
    "hbros": ("site_hbros.py", True, "https://hentaibros.net"),
    "hcity": ("site_hcity.py", True, "https://www.hentaicity.com"),
    "hmama": ("site_hmama.py", True, "https://hentaimama.io"),
    "anipm": ("site_anipm.py", False, "https://anipm.pk"),
}


def test_round2_dedicated_modules_are_registered_and_parse_their_own_sites():
    from animedl.scraper import anime_sites, catalog, sites

    assert len(sites.MODULES) >= 148
    for key, (filename, adult, base) in {**NEW_KEYS, **UPGRADED_KEYS}.items():
        module = ROOT / "animedl" / "scraper" / "sites" / filename
        assert module.is_file(), key
        source = module.read_text(encoding="utf8")
        for func in ("def search", "def series", "def sources"):
            assert func in source, f"{key} missing {func}"
        assert "_generic_site" not in source
        site = anime_sites.SITES[key]
        assert site.adult is adult
        assert site.enabled is True
        assert site.base_url.rstrip("/") == base.rstrip("/")
        assert callable(site.search) and callable(site.series) and callable(site.sources)

    rows = {row["key"]: row for row in catalog.source_rows(include_adult=True)}
    for key, (_filename, adult, _base) in {**NEW_KEYS, **UPGRADED_KEYS}.items():
        assert key in rows
        assert rows[key]["adult"] is adult
        assert rows[key]["enabled"] is True


def test_anipm_was_re_enabled_and_removed_from_dead_sources():
    from animedl.scraper import anime_sites, catalog

    assert "anipm" not in anime_sites.DEAD_SOURCES
    site = anime_sites.SITES["anipm"]
    assert site.enabled is True
    assert site.base_url == "https://anipm.pk"
    rows = {row["key"]: row for row in catalog.source_rows(include_adult=True)}
    assert rows["anipm"]["disabled"] is False
    health = catalog.source_health()
    assert health["enabled"] >= 107
    assert health["disabled"] == len([
        key for key in anime_sites.DEAD_SOURCES if key in anime_sites.SITES
    ])


def test_new_sites_are_searchable_through_catalog_and_adult_gated():
    from animedl.scraper import anime_sites, catalog

    calls = []

    def make_site(key, adult=False):
        def search(query):
            calls.append(key)
            return [{"id": f"{key}:1", "title": f"{key} result", "url": "https://example.test/1"}]
        return anime_sites.Site(
            key=key, name=key.title(), adult=adult, search=search,
            series=lambda raw: None, sources=lambda url, h="": [], base_url="https://example.test",
        )

    fake = {"new_sfw": make_site("new_sfw"), "new_adult": make_site("new_adult", True)}
    with patch.dict(anime_sites.SITES, fake, clear=True):
        rows = asyncio.run(catalog.search_all("test", keys=["new_sfw", "new_adult"], deadline=3))
    assert calls == ["new_sfw"]
    assert [row["id"] for row in rows] == ["new_sfw:1"]

    calls.clear()
    catalog.clear_caches()
    with patch.dict(anime_sites.SITES, fake, clear=True), patch.object(
        catalog, "adult_enabled", return_value=True
    ):
        rows = asyncio.run(catalog.search_all(
            "test", keys=["new_sfw", "new_adult"], deadline=3, allow_adult=True))
    assert set(calls) == {"new_sfw", "new_adult"}
    assert {row["id"] for row in rows} == {"new_sfw:1", "new_adult:1"}


def test_stream_ranking_unescapes_filters_ads_and_folds_query_variants():
    from animedl.scraper import catalog

    ranked = catalog.rank_streams([
        "https://cdn.example/video/master.m3u8?token=a&amp;quality=1080",
        "https://cdn.example/video/master.m3u8?token=b",
        "https://adtng.com/get/123",
        "https://cbox.ws/box/?boxid=1",
        "https://cdn.example/video/720.mp4",
        "https://cdn.example/video/1080.mp4",
    ])
    assert ranked[0] == "https://cdn.example/video/master.m3u8?token=a&quality=1080"
    assert sum("master.m3u8" in url for url in ranked) == 1
    assert not any("adtng" in url or "cbox" in url for url in ranked)
    assert "https://cdn.example/video/1080.mp4" in ranked


def test_metadata_rich_results_win_ties_in_ranking():
    from animedl.scraper import catalog

    sparse = {"id": "a:1", "title": "Naruto", "source": "A", "url": "https://a.test/1"}
    rich = {
        "id": "b:1", "title": "Naruto", "source": "B", "url": "https://b.test/1",
        "cover": "https://b.test/c.jpg", "year": 2002, "rating": "8.0",
        "description": "Ninja story", "genres": ["Action"], "episode_count": 220,
    }
    ranked = catalog.rank_search_results("naruto", [sparse, rich])
    assert ranked[0]["id"] == "b:1"
    assert catalog._metadata_score(rich) > catalog._metadata_score(sparse)


def test_round2_source_health_and_console_inventory_include_new_sites():
    import console_features
    from animedl.scraper import catalog

    items = {item["key"]: item for item in console_features.build_source_inventory({})}
    for key in list(NEW_KEYS) + ["anipm"]:
        assert key in items
        assert items[key]["enabled"] is True
        assert items[key]["disabled"] is False
    health = catalog.source_health()
    assert health["total"] >= 160
    assert health["adult"] >= 46
