"""Editing a card that carries an image updates its caption, not its text.

A photo message has no text field, so a text edit is rejected by Telegram and the
card lost its caption. MOCK: messages are stubs. No Telegram.
"""

import asyncio
from types import SimpleNamespace

from wzgram.errors import MessageNotModified

import uikit


class PhotoCard:
    id = 11
    chat = SimpleNamespace(id=5)
    photo = SimpleNamespace(file_id="cover")

    def __init__(self, error=None):
        self.error = error
        self.captions = []

    async def edit_caption(self, caption, parse_mode=None, reply_markup=None):
        self.captions.append(caption)
        if self.error is not None:
            raise self.error
        return self

    async def edit_text(self, *_a, **_k):
        raise AssertionError("an image card must be edited by its caption")


class TextCard:
    id = 12
    chat = SimpleNamespace(id=5)
    photo = None

    def __init__(self):
        self.texts = []

    async def edit_caption(self, *_a, **_k):
        raise AssertionError("a text card must not get a caption edit")

    async def edit_text(self, text, parse_mode=None, reply_markup=None, **_k):
        self.texts.append(text)
        return self


def test_photo_card_keeps_its_image_and_gets_the_new_caption():
    card = PhotoCard()
    out = asyncio.run(uikit.edit(card, "Downloading 40%", client=None))
    assert out is card
    assert card.captions == ["Downloading 40%"]


def test_photo_caption_is_limited_to_the_caption_size():
    card = PhotoCard()
    asyncio.run(uikit.edit(card, "x" * 3000, client=None))
    assert len(card.captions[0]) <= uikit.CAPTION_LIMIT


def test_unchanged_photo_caption_counts_as_success():
    card = PhotoCard(error=MessageNotModified())
    out = asyncio.run(uikit.edit(card, "same", client=None))
    assert out is card


def test_text_card_still_gets_a_text_edit():
    card = TextCard()
    out = asyncio.run(uikit.edit(card, "plain status", client=None))
    assert out is card
    assert card.texts and "plain status" in card.texts[0]
