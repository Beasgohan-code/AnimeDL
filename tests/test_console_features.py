"""Regression coverage for the dashboard's complete source/link features."""
from __future__ import annotations

import os
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")

from aiohttp import web

import console_api
import console_features
from console_features import LinkPreviewError


class ConsoleFeatureTests(unittest.TestCase):
    def test_inventory_is_complete_and_never_pretends_to_be_probed(self):
        from animedl.scraper import anime_sites, catalog

        items = console_features.build_source_inventory({})
        by_id = {item["id"]: item for item in items}
        self.assertGreaterEqual(len(items), len(anime_sites.SITES))
        for source_id in ("allanime", "animepahe", "hianime", "animetsu", "aniwatch"):
            self.assertIn(source_id, by_id)
        self.assertEqual(by_id["hianime"]["engine"], "provider")
        self.assertTrue(any(item["adult"] for item in items))
        self.assertTrue(all(not item["ok"] for item in items))
        self.assertTrue(all(not item["probed"] for item in items))
        self.assertTrue(all(item["state"] in {"unknown", "restricted"} for item in items))
        summary = console_features.source_health_summary(items)
        self.assertEqual(summary["total"], len(items))
        self.assertEqual(summary["probed"], 0)
        self.assertNotIn("anikoto", by_id)  # alias of the legacy animetsu slot
        self.assertNotIn("animesalt", by_id)  # alias of the legacy aniwatch slot
        self.assertEqual(
            console_api._catalog(items)["sources"],
            len(catalog.source_rows(include_adult=True)),
        )

    def test_adult_probe_fails_closed_even_when_caller_requests_it(self):
        entry = {"id": "hanime", "adult": True, "engine": "catalog"}
        with patch("animedl.scraper.catalog.adult_enabled", return_value=False), patch(
            "anime_sources.base.get_provider", side_effect=AssertionError("must not probe")
        ):
            result = console_features.probe_source(entry, allow_adult=True)
        self.assertEqual(result["state"], "restricted")
        self.assertEqual(result["probe"], "skipped")
        self.assertFalse(result["probed"])
        self.assertFalse(result["ok"])

    def test_empty_catalog_search_is_not_reported_healthy(self):
        from animedl.scraper import anime_sites, catalog  # load registry before patching

        site = SimpleNamespace(search=lambda query: [])
        with patch.dict(anime_sites.SITES, {"demo": site}, clear=True), patch(
            "animedl.scraper.anime_sites.mark_bad"
        ), patch("animedl.scraper.anime_sites.health_state", return_value="shaky"):
            result = console_features.probe_source(
                {"id": "demo", "engine": "catalog", "adult": False}, timeout=1,
            )
        self.assertFalse(result["ok"])
        self.assertFalse(result["reachable"])
        self.assertEqual(result["state"], "shaky")
        self.assertEqual(result["probe"], "empty")

    def test_metadata_parser_extracts_safe_details_and_relative_links(self):
        document = """
        <html><head>
          <title>Fallback title</title>
          <meta property="og:title" content=" Frieren: <b>Beyond Journey's End</b> ">
          <meta property="og:description" content="A quiet journey &amp; a new adventure.">
          <meta property="og:image" content="/covers/frieren.jpg">
          <meta property="og:url" content="https://example.com/anime/frieren">
          <meta name="keywords" content="anime, fantasy, journey">
          <script type="application/ld+json">
            {"@type":"TVSeries","name":"Frieren","author":{"name":"AnimeDL"},
             "datePublished":"2026-12-06","aggregateRating":{"ratingValue":8.7},
             "genre":[{"name":"Fantasy"}]}
          </script>
        </head><body>
          <a href="/episodes/12">Episode 12</a>
          <a href="javascript:alert(1)">Unsafe</a>
          <a href="http://127.0.0.1/private">Private</a>
          <img src="/images/episode.jpg">
        </body></html>
        """
        parsed = console_features.parse_link_metadata(document, "https://example.com/anime/frieren")
        metadata = parsed["metadata"]
        self.assertEqual(metadata["title"], "Frieren: Beyond Journey's End")
        self.assertEqual(metadata["description"], "A quiet journey & a new adventure.")
        self.assertEqual(metadata["image"], "https://example.com/covers/frieren.jpg")
        self.assertEqual(metadata["canonical"], "https://example.com/anime/frieren")
        self.assertEqual(metadata["year"], "2026")
        self.assertEqual(metadata["rating"], "8.7")
        self.assertEqual(metadata["author"], "AnimeDL")
        self.assertEqual(metadata["genres"], ["Fantasy"])
        self.assertEqual(parsed["links"][0]["url"], "https://example.com/episodes/12")
        self.assertTrue(all(not link["url"].startswith("javascript:") for link in parsed["links"]))
        self.assertTrue(all("127.0.0.1" not in link["url"] for link in parsed["links"]))
        self.assertNotIn("<b>", metadata["title"])

    def test_private_and_non_http_links_are_rejected(self):
        with self.assertRaises(LinkPreviewError):
            console_features.fetch_link_metadata("file:///etc/passwd")
        address = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
        with patch("console_features.socket.getaddrinfo", return_value=address):
            with self.assertRaises(LinkPreviewError):
                console_features.fetch_link_metadata("http://example.com/")

    def test_new_routes_are_registered_without_duplicate_legacy_routes(self):
        app = web.Application()
        console_api.register_routes(app)
        routes = {
            (route.method, getattr(route.resource, "canonical", ""))
            for route in app.router.routes() if route.resource is not None
        }
        for route in (
            ("GET", "/api/v1/sources"),
            ("POST", "/api/v1/sources/probe"),
            ("POST", "/api/v1/sources/{source_id}/probe"),
            ("GET", "/api/v1/links/preview"),
            ("POST", "/api/v1/links/preview"),
            ("GET", "/api/v1/links"),
        ):
            self.assertIn(route, routes)
        self.assertIn(("POST", "/api/v1/cancel"), routes)
        self.assertIn(("POST", "/api/v1/queue/clear"), routes)


if __name__ == "__main__":
    unittest.main()
