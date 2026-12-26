"""Startup waits out a bot-login FloodWait instead of crashing the process.

Regression: auth.ImportBotAuthorization returned FLOOD_WAIT (400-700 s). The
exception escaped main.run(), the process exited, Render restarted it, and the
next sign-in was rate-limited again: a crash loop that renewed the wait.

MOCK: no Telegram. The client's start/stop and asyncio.sleep are stubbed.
"""

import asyncio

import shared


class FloodWait(Exception):
    """Shaped like the library's FloodWait: a ``value`` in seconds."""

    def __init__(self, value):
        super().__init__(f"A wait of {value} seconds is required")
        self.value = value


class _Client:
    def __init__(self, fail_times, wait=420):
        self.fail_times = fail_times
        self.wait = wait
        self.starts = 0
        self.stops = 0

    async def start(self):
        self.starts += 1
        if self.starts <= self.fail_times:
            raise FloodWait(self.wait)

    async def stop(self):
        self.stops += 1


def _run(coro):
    return asyncio.run(coro)


def test_flood_wait_is_waited_out_then_start_succeeds(monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(shared.asyncio, "sleep", fake_sleep)
    client = _Client(fail_times=1, wait=420)
    _run(shared.start_with_flood_wait(client))
    assert client.starts == 2
    assert client.stops == 1          # disconnect before retrying
    assert slept and slept[0] >= 420  # waited at least the server's value


def test_other_errors_still_raise(monkeypatch):
    class Boom(Exception):
        pass

    class Bad(_Client):
        async def start(self):
            raise Boom("bad token")

    try:
        _run(shared.start_with_flood_wait(Bad(fail_times=0)))
    except Boom:
        return
    raise AssertionError("non-flood errors must not be swallowed")


def test_absurdly_long_wait_is_not_waited_forever(monkeypatch):
    async def fake_sleep(seconds):
        raise AssertionError("must not sleep past the cap")

    monkeypatch.setattr(shared.asyncio, "sleep", fake_sleep)
    client = _Client(fail_times=5, wait=10 * 24 * 3600)
    try:
        _run(shared.start_with_flood_wait(client))
    except FloodWait:
        return
    raise AssertionError("an over-cap wait should surface, not hang")
