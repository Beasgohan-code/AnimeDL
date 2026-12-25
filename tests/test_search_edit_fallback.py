"""handle_url: a search status card that Telegram no longer accepts (deleted by
the user, or expired) must not raise MESSAGE_ID_INVALID. A fresh card is sent.

MOCK: the status message and uikit.send are stubs. No Telegram.
"""

import asyncio
from types import SimpleNamespace

from wzgram.errors import MessageIdInvalid, MessageNotModified

from animedl.telegram.plugins import search


class _Status:
    def __init__(self, error=None):
        self.error = error
        self.edits = []

    async def edit_text(self, text, **_kw):
        self.edits.append(text)
        if self.error is not None:
            raise self.error
        return self


def _chat_message(chat_id=5):
    return SimpleNamespace(chat=SimpleNamespace(id=chat_id))


def test_deleted_status_card_is_replaced_not_raised(monkeypatch):
    sent = []

    async def fake_send(client, chat_id, html_text, **_kw):
        sent.append((chat_id, html_text))
        return "NEW-CARD"

    monkeypatch.setattr(search.uikit, "send", fake_send)
    out = asyncio.run(search._finish_status_card(
        None, _chat_message(), _Status(MessageIdInvalid()), "<b>results</b>", None,
    ))
    assert out == "NEW-CARD"
    assert sent == [(5, "<b>results</b>")]


def test_live_status_card_is_edited_in_place(monkeypatch):
    sent = []

    async def fake_send(*_a, **_kw):
        sent.append(True)

    monkeypatch.setattr(search.uikit, "send", fake_send)
    status = _Status()
    out = asyncio.run(search._finish_status_card(
        None, _chat_message(), status, "<b>results</b>", None,
    ))
    assert out is status and status.edits == ["<b>results</b>"]
    assert sent == []


def test_unchanged_card_is_not_resent(monkeypatch):
    sent = []

    async def fake_send(*_a, **_kw):
        sent.append(True)

    monkeypatch.setattr(search.uikit, "send", fake_send)
    status = _Status(MessageNotModified())
    out = asyncio.run(search._finish_status_card(
        None, _chat_message(), status, "<b>results</b>", None,
    ))
    assert out is status and sent == []


def test_handle_url_is_still_a_registered_handler_and_the_helper_is_not():
    # A decorator placed above the helper would make Pyrogram call it as a
    # message handler, and handle_url would silently stop receiving messages.
    assert getattr(search.handle_url, "handlers", None), "handle_url lost its @Client.on_message"
    assert not getattr(search._finish_status_card, "handlers", None)
