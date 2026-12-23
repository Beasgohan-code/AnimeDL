"""Focused tests for the optional standalone keep-alive runner."""
from __future__ import annotations

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import keep_alive


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        status = 200 if self.path == "/live" else 503
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"ok" if status == 200 else b"unavailable")

    def log_message(self, *args):
        pass


class KeepAliveTests(unittest.TestCase):
    def test_render_url_is_normalized_to_live(self):
        env = {"RENDER_EXTERNAL_URL": "https://anime.example.onrender.com/"}
        self.assertEqual(
            keep_alive.resolve_target(env),
            "https://anime.example.onrender.com/live",
        )

    def test_explicit_full_url_is_preserved(self):
        env = {"KEEP_ALIVE_PING_URL": "https://example.test/health?full=1"}
        self.assertEqual(
            keep_alive.resolve_target(env),
            "https://example.test/health?full=1",
        )

    def test_local_fallback_uses_configured_port(self):
        self.assertEqual(
            keep_alive.resolve_target({"PORT": "9123"}),
            "http://127.0.0.1:9123/health",
        )

    def test_invalid_url_is_rejected(self):
        with self.assertRaises(ValueError):
            keep_alive.resolve_target({"KEEP_ALIVE_PING_URL": "ftp://example.test/file"})

    def test_ping_once_checks_real_http_status(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        env = {"KEEP_ALIVE_ENABLED": "true", "KEEP_ALIVE_SELF_PING": "true"}
        try:
            runner = keep_alive.KeepAlive(env, target=f"{base}/live", timeout=2)
            self.assertTrue(runner.ping_once())
            self.assertEqual(runner.failed, 0)

            runner.target = f"{base}/health"
            self.assertFalse(runner.ping_once())
            self.assertEqual(runner.failed, 1)
            self.assertEqual(runner.last_error, "HTTP 503")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_disabled_runner_does_not_make_a_request(self):
        def unexpected_open(*args, **kwargs):
            raise AssertionError("disabled keep-alive attempted a request")

        runner = keep_alive.KeepAlive(
            {"KEEP_ALIVE_ENABLED": "false"},
            target="https://example.test/live",
            opener=unexpected_open,
        )
        self.assertFalse(runner.ping_once())
        self.assertEqual(runner.total, 0)


if __name__ == "__main__":
    unittest.main()
