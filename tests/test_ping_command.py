"""Mocked regression tests for the Telegram /ping command."""
from __future__ import annotations

import asyncio
import inspect
import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")

from animedl.telegram.plugins import admin_cmds


def _run(coro):
    """Run a coroutine without clearing the loop used by other test modules."""
    try:
        previous = asyncio.get_event_loop()
    except RuntimeError:
        previous = None
    try:
        return asyncio.run(coro)
    finally:
        if previous is None or previous.is_closed():
            previous = asyncio.new_event_loop()
        asyncio.set_event_loop(previous)


class _StatusMessage:
    pass


class _IncomingMessage:
    def __init__(self):
        self.status = _StatusMessage()
        self.replies = []

    async def reply(self, text, **kwargs):
        self.replies.append((text, kwargs))
        return self.status


class PingCommandTests(unittest.TestCase):
    def test_handler_uses_monotonic_latency_and_shared_uptime(self):
        message = _IncomingMessage()
        edited = {}

        async def fake_edit(target, panel, client=None, **kwargs):
            edited["target"] = target
            edited["panel"] = panel
            return target

        with (
            patch.object(admin_cmds.time, "perf_counter", side_effect=[100.0, 100.125]),
            patch.object(admin_cmds, "_ping_uptime", return_value="1m 2s"),
            patch.object(admin_cmds.uikit, "edit", new=fake_edit),
        ):
            _run(admin_cmds.handle_ping(None, message))

        self.assertIs(edited["target"], message.status)
        self.assertIn("125.00 ms", edited["panel"])
        self.assertIn("Excellent", edited["panel"])
        self.assertIn("1m 2s", edited["panel"])
        self.assertEqual(len(message.replies), 1)

    def test_ping_filter_accepts_private_and_group_chats(self):
        handler = next(handler for handler, _ in admin_cmds.handle_ping.handlers)
        command_filter = handler.filters
        client = SimpleNamespace(me=SimpleNamespace(username="animedl_bot"))

        async def matches(chat_type):
            message = SimpleNamespace(
                text="/ping",
                chat=SimpleNamespace(type=chat_type),
                from_user=SimpleNamespace(id=1),
                entities=[],
            )
            result = command_filter(client, message)
            if inspect.isawaitable(result):
                result = await result
            return result

        for chat_type in ("private", "group", "supergroup"):
            with self.subTest(chat_type=chat_type):
                self.assertTrue(_run(matches(chat_type)))

    def test_uptime_uses_bot_stats_start_time(self):
        from leechbot.utility.variables import BotStats

        previous = BotStats.start_time
        BotStats.start_time = datetime.now() - timedelta(seconds=65)
        try:
            self.assertTrue(admin_cmds._ping_uptime().startswith("1m"))
        finally:
            BotStats.start_time = previous

    def test_anime_help_advertises_ping(self):
        from Script import Dead

        self.assertIn("/ping", Dead.HELP_TXT)

    def test_admin_panels_share_the_process_start_timestamp(self):
        from leechbot.utility.variables import BotStats
        from animedl.telegram.plugins.callbacks import admin as admin_callbacks

        self.assertEqual(admin_callbacks.BOT_START_TIME, BotStats.start_time.timestamp())


if __name__ == "__main__":
    unittest.main()
