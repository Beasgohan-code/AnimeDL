"""The ban notice from check_ban is a card, and a banned user never reaches the handler.

MOCK: db.is_user_banned is a stub; uikit.reply is a recorder. No network, no MongoDB.
"""

import asyncio
from types import SimpleNamespace

import uikit
from animedl.telegram import decorators


def test_banned_user_gets_a_card_and_handler_is_skipped(monkeypatch):
    async def banned(uid):
        return True

    monkeypatch.setattr(decorators.db, "is_user_banned", banned)
    shown = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        shown.append(html_text)
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    ran = []

    @decorators.check_ban
    async def handler(client, message):
        ran.append(True)

    message = SimpleNamespace(from_user=SimpleNamespace(id=5), chat=SimpleNamespace(id=5))
    asyncio.run(handler(object(), message))

    assert ran == []
    assert len(shown) == 1
    assert "Access restricted" in shown[0]
    assert "banned from using this bot" in shown[0]
    assert "Wᴛғ" not in shown[0]
