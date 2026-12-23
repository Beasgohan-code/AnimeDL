"""Regressions for Wzgram's concurrent SQLite update path."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from telegram_storage import SerializedSQLiteStorage
from wzgram.storage.sqlite_storage import SQLiteStorage


def run(coro):
    return asyncio.run(coro)


def test_concurrent_peer_username_and_state_writes_are_serialized(tmp_path):
    async def scenario():
        storage = SerializedSQLiteStorage("updates", tmp_path)
        await storage.open()

        async def writer(peer_id):
            for sequence in range(30):
                await storage.update_peers([
                    (peer_id, sequence, "user", None),
                ])
                await storage.update_usernames([
                    (peer_id, [f"user{peer_id}"]),
                ])
                await storage.update_state(
                    (0, sequence, None, int(time.time()), 0)
                )

        # This is the shape that raised sqlite3.InterfaceError with the
        # unguarded Wzgram storage backend.
        await asyncio.gather(*(writer(peer_id) for peer_id in range(12)))
        await asyncio.sleep(0.05)

        rows = await storage.conn.execute_fetchall(
            "SELECT id, username FROM usernames ORDER BY id"
        )
        assert [row[0] for row in rows] == list(range(12))
        state = await storage.update_state()
        assert state and state[0][0] == 0
        await storage.close()

    run(scenario())


def test_serialized_storage_preserves_existing_session_and_peers(tmp_path):
    async def scenario():
        original = SQLiteStorage("existing", tmp_path)
        await original.open()
        await original.api_id(12345)
        await original.user_id(6789)
        await original.auth_key(b"session-key")
        await original.update_peers([(42, 99, "user", None)])
        await original.update_usernames([(42, ["example"])])
        await original.close()

        storage = SerializedSQLiteStorage("existing", tmp_path)
        await storage.open()
        assert await storage.api_id() == 12345
        assert await storage.user_id() == 6789
        assert await storage.auth_key() == b"session-key"
        peer = await storage.get_peer_by_id(42)
        assert peer.user_id == 42
        assert peer.access_hash == 99
        assert await storage.get_peer_by_username("example") is not None
        await storage.close()

    run(scenario())


def test_shared_client_uses_serialized_storage_without_renaming_session():
    import shared

    storage = shared.app.storage
    assert isinstance(storage, SerializedSQLiteStorage)
    assert storage.database.name == "animedl_session.session"
