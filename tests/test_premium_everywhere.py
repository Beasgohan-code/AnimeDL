"""Premium emoji on every outgoing message, enforced in AnimeDLClient.

MOCK: Wzgram's own send/edit methods are replaced by recorders, so the test
checks what AnimeDLClient passes to them.  No Telegram call is made.
"""

import asyncio

import pytest
from wzgram import Client
from wzgram.enums import ParseMode

import telegram_client
from animedl import ui


@pytest.fixture
def premium_on():
    previous = ui.emoji.on
    ui.emoji.set_enabled(True)
    yield
    ui.emoji.set_enabled(previous)


@pytest.fixture
def recorder(monkeypatch):
    calls = []

    def make(name):
        async def fake(self, *args, **kwargs):
            calls.append((name, args, kwargs))
            return "ok"
        return fake

    for name in ("send_message", "edit_message_text", "send_photo",
                 "send_video", "send_document", "send_animation",
                 "edit_message_caption"):
        monkeypatch.setattr(Client, name, make(name))
    return calls


@pytest.fixture
def client():
    return telegram_client.AnimeDLClient.__new__(telegram_client.AnimeDLClient)


def _mapped_emoji():
    """An emoji that the bundled premium catalogue actually maps."""
    for char in ("✅", "❌", "⚠️", "🔄", "📥"):
        if ui.emoji.ids.get(char):
            return char
    pytest.skip("no mapped emoji in the bundled catalogue")


def test_send_message_text_gets_premium_emoji(premium_on, recorder, client):
    char = _mapped_emoji()
    asyncio.run(client.send_message(1, f"<b>Done</b> {char}"))
    _, args, kwargs = recorder[-1]
    text = args[1] if len(args) > 1 else kwargs["text"]
    assert "<tg-emoji emoji-id=" in text
    assert "<b>Done</b>" in text


def test_edit_message_text_positional_text_gets_premium_emoji(premium_on, recorder, client):
    char = _mapped_emoji()
    asyncio.run(client.edit_message_text(1, 2, f"Saved {char}"))
    _, args, _ = recorder[-1]
    assert "<tg-emoji emoji-id=" in args[2]


def test_caption_gets_premium_emoji(premium_on, recorder, client):
    char = _mapped_emoji()
    asyncio.run(client.send_photo(1, "photo.jpg", caption=f"Title {char}"))
    assert "<tg-emoji emoji-id=" in recorder[-1][2]["caption"]


def test_plain_text_mode_is_left_alone(premium_on, recorder, client):
    char = _mapped_emoji()
    asyncio.run(client.send_message(1, f"*bold* {char}", parse_mode=ParseMode.MARKDOWN))
    assert recorder[-1][1][1] == f"*bold* {char}"


def test_explicit_entities_are_left_alone(premium_on, recorder, client):
    """Entities are offsets into the text; changing the text would break them."""
    from types import SimpleNamespace
    char = _mapped_emoji()
    text = f"Hi {char}"
    entity = SimpleNamespace(type="bold", offset=0, length=2)
    asyncio.run(client.send_message(1, text, entities=[entity]))
    assert recorder[-1][1][1] == text


def test_conversion_that_exceeds_the_limit_is_discarded(premium_on, recorder, client):
    char = _mapped_emoji()
    long_text = "a" * (telegram_client.TEXT_LIMIT - 10) + f" {char} {char} {char} {char}"
    asyncio.run(client.send_message(1, long_text))
    assert recorder[-1][1][1] == long_text


def test_conversion_is_idempotent(premium_on, recorder, client):
    char = _mapped_emoji()
    once = telegram_client.premiumize_html(f"x {char}", telegram_client.TEXT_LIMIT)
    twice = telegram_client.premiumize_html(once, telegram_client.TEXT_LIMIT)
    assert once == twice
    assert twice.count("<tg-emoji") == once.count("<tg-emoji")


def test_premium_stays_on_when_asked_to_disable(recorder, client):
    """Premium emoji are always on by design; the toggle is a compatibility no-op."""
    ui.emoji.set_enabled(False)
    char = _mapped_emoji()
    asyncio.run(client.send_message(1, f"x {char}"))
    assert "<tg-emoji emoji-id=" in recorder[-1][1][1]
