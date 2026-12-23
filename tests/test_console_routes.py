"""Regression tests for console HTTP probe routes."""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")

from aiohttp import web

import console_api


class ConsoleRouteTests(unittest.TestCase):
    def test_console_routes_support_get_and_head_without_duplicates(self):
        app = web.Application()
        console_api.register_routes(app)
        # Registration is intentionally idempotent; a second mount must not
        # trigger aiohttp's duplicate-route guard or duplicate the HEAD route.
        console_api.register_routes(app)

        routes = [
            (route.method, getattr(route.resource, "canonical", ""))
            for route in app.router.routes()
            if route.resource is not None
        ]
        for path in ("/", "/dashboard", "/console"):
            with self.subTest(path=path):
                self.assertEqual(routes.count(("GET", path)), 1)
                self.assertEqual(routes.count(("HEAD", path)), 1)
        for method, path in (
            ("GET", "/api/queue"), ("GET", "/api/stats"),
            ("GET", "/api/settings"), ("POST", "/api/cancel"),
            ("POST", "/api/queue/clear"),
        ):
            with self.subTest(method=method, path=path):
                self.assertEqual(routes.count((method, path)), 1)


if __name__ == "__main__":
    unittest.main()
