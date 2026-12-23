#!/usr/bin/env python3
"""Optional Fiona-style standalone keep-alive runner for AnimeDL.

AnimeDL's normal ``main.py`` process already starts the in-process keep-alive
loop in :mod:`reliability`.  This module is a separate, optional ping process
for deployments that want a sidecar.  It deliberately does **not** bind a port,
start a web server, or start Telegram; use it only when you intentionally want
a second keep-alive process.

Run once::

    python3 keep_alive.py --once

Run continuously::

    python3 keep_alive.py

``KEEP_ALIVE_PING_URL`` (or legacy ``KEEP_ALIVE_URL``) is used verbatim.  If it
is unset, ``RENDER_EXTERNAL_URL`` is converted to its public ``/live`` endpoint;
without a public URL the runner pings the local ``/health`` endpoint.
"""
from __future__ import annotations

import argparse
import logging
import os
import threading
import time
from typing import Mapping
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

# Match main.py's .env behavior without importing the Telegram application.
try:
    from dotenv import load_dotenv
except ImportError:  # the runner remains usable with only the standard library
    pass
else:
    load_dotenv()

log = logging.getLogger("animedl.keepalive")

_DEFAULT_INTERVAL = 300
_DEFAULT_TIMEOUT = 10
_DEFAULT_START_DELAY = 25
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _environment(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _raw(env: Mapping[str, str], name: str) -> str:
    return str(env.get(name, "") or "").strip()


def _env_bool(name: str, default: bool, env: Mapping[str, str]) -> bool:
    raw = _raw(env, name)
    if not raw:
        return default
    value = raw.lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be true/false, yes/no, on/off, or 1/0")


def _env_int(
    name: str,
    default: int,
    minimum: int,
    maximum: int,
    env: Mapping[str, str],
) -> int:
    raw = _raw(env, name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _env_float(
    name: str,
    default: float,
    minimum: float,
    maximum: float,
    env: Mapping[str, str],
) -> float:
    raw = _raw(env, name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _validate_http_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("keep-alive URL must be an absolute HTTP(S) URL")
    return url


def local_url(env: Mapping[str, str] | None = None) -> str:
    """Return the local health endpoint used when no public URL is configured."""
    env = _environment(env)
    raw_port = _raw(env, "KEEP_ALIVE_PORT") or _raw(env, "PORT") or "8080"
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("KEEP_ALIVE_PORT/PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("KEEP_ALIVE_PORT/PORT must be between 1 and 65535")
    return f"http://127.0.0.1:{port}/health"


def resolve_target(env: Mapping[str, str] | None = None) -> str:
    """Resolve the standalone ping target from environment variables.

    Explicit full URLs are preserved so callers can choose ``/health``, ``/live``,
    or another endpoint.  Render's automatic base URL is normalized to ``/live``.
    """
    env = _environment(env)
    explicit = _raw(env, "KEEP_ALIVE_PING_URL") or _raw(env, "KEEP_ALIVE_URL")
    if explicit:
        return _validate_http_url(explicit)

    public = _raw(env, "RENDER_EXTERNAL_URL")
    if not public:
        hostname = _raw(env, "RENDER_EXTERNAL_HOSTNAME")
        if hostname:
            public = hostname if "://" in hostname else f"https://{hostname}"
    if not public:
        return local_url(env)

    parsed = urlsplit(public)
    _validate_http_url(public)
    path = parsed.path.rstrip("/")
    if not path.endswith(("/live", "/ping")):
        path = f"{path}/live" if path else "/live"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


class KeepAlive:
    """A small thread-safe-stop, standard-library HTTP self-ping loop."""

    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        *,
        target: str | None = None,
        interval: float | None = None,
        timeout: float | None = None,
        start_delay: float | None = None,
        opener=None,
    ):
        self.env = _environment(env)
        self.enabled = _env_bool("KEEP_ALIVE_ENABLED", True, self.env) and _env_bool(
            "KEEP_ALIVE_SELF_PING", True, self.env
        )
        self.interval = (
            float(interval)
            if interval is not None
            else _env_int(
                "KEEP_ALIVE_SELF_PING_INTERVAL",
                _env_int("KEEP_ALIVE_INTERVAL", _DEFAULT_INTERVAL, 30, 86400, self.env),
                30,
                86400,
                self.env,
            )
        )
        self.timeout = (
            float(timeout)
            if timeout is not None
            else _env_int("KEEP_ALIVE_PING_TIMEOUT", _DEFAULT_TIMEOUT, 1, 60, self.env)
        )
        self.start_delay = (
            float(start_delay)
            if start_delay is not None
            else _env_float(
                "KEEP_ALIVE_SELF_PING_START_DELAY",
                _DEFAULT_START_DELAY,
                0,
                300,
                self.env,
            )
        )
        if self.interval <= 0 or self.timeout <= 0 or self.start_delay < 0:
            raise ValueError("keep-alive interval/timeout must be positive and delay non-negative")
        self.target = _validate_http_url(target) if target is not None else resolve_target(self.env)
        self._opener = opener or urlopen
        self._stop = threading.Event()
        self.total = 0
        self.failed = 0
        self.last_success = None
        self.last_error = None

    def ping_once(self) -> bool:
        """Send one request and return whether it received a 2xx/3xx response."""
        if not self.enabled:
            return False
        self.total += 1
        request = Request(self.target, headers={"User-Agent": "AnimeDL-KeepAlive/1.0"})
        try:
            with self._opener(request, timeout=self.timeout) as response:
                status = getattr(response, "status", None)
                if status is None:
                    status = response.getcode()
                if status is not None and not 200 <= int(status) < 400:
                    raise RuntimeError(f"HTTP {status}")
        except HTTPError as exc:
            self.failed += 1
            self.last_error = f"HTTP {exc.code}"
            log.warning("keep-alive ping failed: %s (%s)", self.target, self.last_error)
            return False
        except Exception as exc:  # network errors must not kill the ping loop
            self.failed += 1
            self.last_error = str(exc) or type(exc).__name__
            log.warning("keep-alive ping failed: %s (%s)", self.target, self.last_error)
            return False
        self.last_success = time.monotonic()
        self.last_error = None
        log.debug("keep-alive ping succeeded: %s", self.target)
        return True

    def run(self) -> int:
        """Run until :meth:`stop` is called; return a process exit code."""
        if not self.enabled:
            log.info("Keep-alive disabled; set KEEP_ALIVE_ENABLED=true to enable it")
            return 0
        log.info("Keep-alive active — pinging %s every %ss", self.target, self.interval)
        if self._stop.wait(self.start_delay):
            return 0
        while not self._stop.is_set():
            self.ping_once()
            if self._stop.wait(self.interval):
                break
        return 0

    def stop(self) -> None:
        self._stop.set()

    def stats(self) -> dict:
        return {
            "enabled": self.enabled,
            "target": self.target,
            "total": self.total,
            "failed": self.failed,
            "last_error": self.last_error,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--once",
        action="store_true",
        help="send one ping now and exit (useful for deployment checks)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    try:
        runner = KeepAlive()
    except ValueError as exc:
        log.error("Invalid keep-alive configuration: %s", exc)
        return 2
    if args.once:
        if not runner.enabled:
            log.info("Keep-alive disabled; nothing to ping")
            return 0
        return 0 if runner.ping_once() else 1
    try:
        return runner.run()
    except KeyboardInterrupt:
        runner.stop()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
