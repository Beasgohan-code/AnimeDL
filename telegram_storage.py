"""Serialized SQLite storage for the shared Telegram client.

Wzgram 3.1.8 can process several update batches at once.  Its SQLite backend
uses ``aiosqlite.executemany()`` for peer and username writes; with the
aiosqlite/sqlite3 combination used by the deployment, overlapping executemany
and other connection operations can raise::

    sqlite3.InterfaceError: bad parameter or other API misuse

The failure is in the connection, not in a Telegram peer.  This module keeps
the existing session file and authentication data, but gives every database
operation the same re-entrant async lock.  The lock is re-entrant because
Wzgram's ``open()``/``update()`` methods call other storage methods internally.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from functools import wraps

from wzgram.storage.sqlite_storage import SQLiteStorage


def _serialized(method):
    """Run a storage method while holding the instance's re-entrant lock."""

    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        async with self._storage_operation():
            return await method(self, *args, **kwargs)

    return wrapped


class SerializedSQLiteStorage(SQLiteStorage):
    """SQLiteStorage with atomic, non-overlapping connection operations.

    The public constructor is identical to Wzgram's so it can be supplied as
    ``Client(storage_engine=...)`` without changing the session name or path.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._storage_lock = asyncio.Lock()
        self._storage_owner = None
        self._storage_depth = 0

    @asynccontextmanager
    async def _storage_operation(self):
        """Serialize operations, allowing nested Wzgram storage calls.

        A task already owning the lock must not try to acquire it again: for
        example, ``open()`` calls ``create()`` and ``update()`` calls
        ``version()``.  Other tasks wait until the outer operation finishes.
        """
        task = asyncio.current_task()
        if self._storage_owner is task:
            self._storage_depth += 1
            try:
                yield
            finally:
                self._storage_depth -= 1
            return

        await self._storage_lock.acquire()
        self._storage_owner = task
        self._storage_depth = 1
        try:
            yield
        finally:
            self._storage_depth -= 1
            if self._storage_depth == 0:
                self._storage_owner = None
                self._storage_lock.release()

    # These methods either execute SQL themselves or call other methods that
    # do.  Decorating the complete high-level operation is important: locking
    # each individual SQL statement would still permit delete/insert and
    # commit interleaving between update batches.
    @_serialized
    async def open(self):
        return await super().open()

    @_serialized
    async def close(self):
        return await super().close()

    @_serialized
    async def delete(self, *args, **kwargs):
        return await super().delete(*args, **kwargs)

    @_serialized
    async def update(self):
        return await super().update()

    @_serialized
    async def create(self):
        return await super().create()

    @_serialized
    async def save(self):
        return await super().save()

    @_serialized
    async def update_peers(self, peers):
        return await super().update_peers(peers)

    @_serialized
    async def update_usernames(self, usernames):
        return await super().update_usernames(usernames)

    @_serialized
    async def update_state(self, value=object):
        return await super().update_state(value)

    @_serialized
    async def version(self, value=object):
        return await super().version(value)

    @_serialized
    async def _fetchone(self, sql, params=()):
        return await super()._fetchone(sql, params)

    @_serialized
    async def _read_attr(self, attr):
        return await super()._read_attr(attr)

    @_serialized
    async def _write_attr(self, attr, value):
        return await super()._write_attr(attr, value)

    @_serialized
    async def _ensure_committed(self):
        return await super()._ensure_committed()

    @_serialized
    async def _maybe_commit(self):
        return await super()._maybe_commit()
