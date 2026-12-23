"""Offline tests for Telegram startup and connection-state handling."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import telegram_client
from telegram_client import connect_with_bounded_session, telegram_connected


def run(coro):
    return asyncio.run(coro)


class _Storage:
    def __init__(self):
        self.values = {
            "server_address": "149.154.167.51",
            "port": 443,
            "dc_id": 5,
            "auth_key": b"key",
            "test_mode": False,
            "user_id": 123,
        }

    async def server_address(self):
        return self.values["server_address"]

    async def port(self):
        return self.values["port"]

    async def dc_id(self):
        return self.values["dc_id"]

    async def auth_key(self):
        return self.values["auth_key"]

    async def test_mode(self):
        return self.values["test_mode"]

    async def user_id(self):
        return self.values["user_id"]


class _Client:
    def __init__(self):
        self.is_connected = False
        self.storage = _Storage()
        self.ipv6 = False
        self.crypto_executor = None
        self.session = None

    async def load_session(self):
        return None


def test_initial_session_start_receives_a_finite_attempt_budget(monkeypatch):
    created = []

    class FakeSession:
        def __init__(self, client, *args, **kwargs):
            self.client = client
            self.kwargs = kwargs
            self.max_attempts = None
            created.append(self)

        async def start(self, max_attempts=None):
            self.max_attempts = max_attempts

    monkeypatch.setattr(telegram_client, "Session", FakeSession)
    client = _Client()
    result = run(connect_with_bounded_session(client, attempts=3))

    assert result is True
    assert len(created) == 1
    assert created[0].max_attempts == 3
    assert client.is_connected is True
    assert created[0].kwargs["server_address"] == "149.154.167.51"


def test_failed_bounded_start_marks_client_disconnected(monkeypatch):
    class FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        async def start(self, max_attempts=None):
            assert max_attempts == 2
            raise TimeoutError("Request timed out")

    monkeypatch.setattr(telegram_client, "Session", FakeSession)
    client = _Client()
    try:
        run(connect_with_bounded_session(client, attempts=2))
    except TimeoutError:
        pass
    else:
        raise AssertionError("startup error was swallowed")
    assert client.is_connected is False


def test_connection_state_uses_session_started_event_not_only_flag():
    async def scenario():
        started = asyncio.Event()
        client = SimpleNamespace(
            is_connected=True,
            session=SimpleNamespace(is_started=started, _closed=False),
        )
        assert telegram_connected(client) is False
        started.set()
        assert telegram_connected(client) is True
        client.session._closed = True
        assert telegram_connected(client) is False
        client.is_connected = False
        assert telegram_connected(client) is False

    run(scenario())


def test_watchdog_detects_failed_session_restart():
    from reliability import Watchdog

    async def scenario():
        started = asyncio.Event()
        app = SimpleNamespace(
            is_connected=True,
            session=SimpleNamespace(is_started=started, _closed=False),
        )
        watchdog = Watchdog(app)
        assert watchdog._check_connection() == "disconnected"
        started.set()
        assert watchdog._check_connection() == "connected"
        assert watchdog._disconnected_since is None

    run(scenario())
