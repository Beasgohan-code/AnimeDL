"""Small Wzgram compatibility helpers used by AnimeDL's single client.

The application pins Wzgram 3.1.8.  Its ``Connect.connect()`` calls
``Session.start()`` without a limit, which means a dead Telegram endpoint can
retry forever before the process supervisor gets a chance to help.  This
module keeps the normal Wzgram connection sequence but supplies a finite
startup attempt count.  It also exposes the real session state to the
watchdog; ``Client.is_connected`` alone remains true after a failed restart.
"""
from __future__ import annotations

from wzgram import Client
from wzgram.session import Session


async def connect_with_bounded_session(client: Client, attempts: int) -> bool:
    """Connect like Wzgram, but bound the initial Session.start retry loop.

    This mirrors Wzgram 3.1.8's Connect.connect implementation.  Keeping the
    sequence here avoids a global monkeypatch of Session.start, which could
    affect unrelated clients or tests in the same process.
    """
    if client.is_connected:
        raise ConnectionError("Client is already connected")

    await client.load_session()

    server_address = await client.storage.server_address()
    port = await client.storage.port()
    if server_address and (":" in server_address) != client.ipv6:
        server_address = port = None

    session = Session(
        client,
        await client.storage.dc_id(),
        await client.storage.auth_key(),
        await client.storage.test_mode(),
        server_address=server_address,
        port=port,
        crypto_executor=client.crypto_executor,
    )
    client.session = session
    client.is_connected = True
    try:
        await session.start(max_attempts=max(1, int(attempts)))
    except BaseException:
        client.is_connected = False
        raise

    return bool(await client.storage.user_id())


class AnimeDLClient(Client):
    """Client with a finite initial Telegram handshake retry budget."""

    def __init__(self, *args, start_attempts: int = 5, **kwargs):
        self.start_attempts = max(1, int(start_attempts))
        super().__init__(*args, **kwargs)

    async def connect(self) -> bool:
        return await connect_with_bounded_session(self, self.start_attempts)


def telegram_connected(client) -> bool:
    """Return whether the client has a live, started main MTProto session.

    Wzgram sets ``is_connected`` before the handshake and does not clear it
    when a background restart fails.  ``Session.is_started`` is the event that
    actually becomes set after a successful handshake.
    """
    if not bool(getattr(client, "is_connected", False)):
        return False

    session = getattr(client, "session", None)
    if session is None or bool(getattr(session, "_closed", False)):
        return False

    started = getattr(session, "is_started", None)
    if hasattr(started, "is_set"):
        return bool(started.is_set())
    if isinstance(started, bool):
        return started

    # Older compatible clients may not expose the event.  Retain their
    # previous is_connected semantics rather than declaring them offline.
    return True
