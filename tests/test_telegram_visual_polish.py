"""Regression coverage for the Telegram-only visual polish pass."""
from __future__ import annotations

import asyncio
import json
import os
import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")

import uikit
from animedl import ui
from animedl.button import Button
from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup


def run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed loop")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


@pytest.fixture(autouse=True)
def _enable_premium_emoji(monkeypatch, tmp_path):
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI", True)
    catalog_file = tmp_path / "premium.json"
    catalog_file.write_text(
        json.dumps({"🔍": "123456", "✅": "123457"}), encoding="utf-8",
    )
    catalog = ui.Emoji(path=catalog_file, custom_path=tmp_path / "missing.json")
    monkeypatch.setattr(ui, "emoji", catalog)


def test_custom_catalog_overrides_and_invalid_entries_are_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI", True)
    built_in = tmp_path / "built-in.json"
    custom = tmp_path / "custom.json"
    built_in.write_text(json.dumps({"🔍": "111", "✅": "222"}), encoding="utf-8")
    custom.write_text(json.dumps({"emojis": {
        "🔍": "333", "🎬": "444", "❌": "not-an-id",
    }}), encoding="utf-8")

    catalog = ui.Emoji(path=built_in, custom_path=custom)
    assert catalog.id("🔍") == "333"
    assert catalog.id("🎬") == "444"
    assert catalog.id("✅") == "222"
    assert catalog.id("❌") is None
    assert catalog.leading("🔍 Search") == ("333", "Search")

    catalog.set_enabled(False)
    assert catalog.leading("🔍 Search") == ("333", "Search")


def test_stock_numeric_ids_are_used_by_default(tmp_path, monkeypatch):
    stock = tmp_path / "assets" / "emoji.json"
    stock.parent.mkdir()
    stock.write_text(json.dumps({"🔍": "123"}), encoding="utf-8")
    monkeypatch.setattr(ui.config, "ROOT", tmp_path)
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI_FILE", "")
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI", True)
    catalog = ui.Emoji()
    assert catalog.on
    assert catalog.id("🔍") == "123"
    assert catalog.leading("🔍 Search") == ("123", "Search")


def test_premium_emoji_stay_on_even_if_disabled_in_config(tmp_path, monkeypatch):
    stock = tmp_path / "assets" / "emoji.json"
    stock.parent.mkdir()
    stock.write_text(json.dumps({"🔍": "123"}), encoding="utf-8")
    monkeypatch.setattr(ui.config, "ROOT", tmp_path)
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI_FILE", "")
    monkeypatch.setattr(ui.config, "PREMIUM_EMOJI", False)
    catalog = ui.Emoji()
    assert catalog.on
    catalog.set_enabled(False)
    assert catalog.on
    assert catalog.leading("🔍 Search") == ("123", "Search")


def test_incomplete_emoji_sequences_stay_standard(tmp_path, monkeypatch):
    built_in = tmp_path / "built-in.json"
    built_in.write_text(json.dumps({"👍": "111"}), encoding="utf-8")
    catalog = ui.Emoji(path=built_in, custom_path=tmp_path / "missing.json")
    monkeypatch.setattr(ui, "emoji", catalog)
    assert catalog.leading("👍🏽 Label") == (None, "👍🏽 Label")
    assert ui.premium("👍🏽 test") == "👍🏽 test"


def test_shared_button_and_raw_keyboard_keep_callbacks_and_source_markup():
    expected = ui.emoji.id("🔍")
    assert expected is not None
    button = Button("🔍 Search", callback_data="start_search")
    assert button.text == "Search"
    assert button.icon_custom_emoji_id == expected
    assert button.callback_data == "start_search"

    original = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔍 Search", callback_data="start_search"),
        InlineKeyboardButton("Plain", url="https://example.test"),
    ]])
    normalized = ui.premium_markup(original)
    first = normalized.inline_keyboard[0][0]
    assert first.text == "Search"
    assert first.icon_custom_emoji_id == expected
    assert first.callback_data == "start_search"
    assert normalized.inline_keyboard[0][1].url == "https://example.test"
    # Delivery must not mutate a keyboard reused by another screen.
    assert original.inline_keyboard[0][0].text == "🔍 Search"
    assert original.inline_keyboard[0][0].icon_custom_emoji_id is None

    standard = ui.standard_markup(normalized)
    standard_button = standard.inline_keyboard[0][0]
    assert standard_button.text == "🔍 Search"
    assert standard_button.icon_custom_emoji_id is None
    assert standard_button.callback_data == "start_search"


def test_uikit_delivery_normalizes_reply_markup(monkeypatch):
    captured = {}

    async def fake_send(client, chat_id, html_text, **kwargs):
        captured.update(chat_id=chat_id, html=html_text, kwargs=kwargs)
        return "sent"

    monkeypatch.setattr(uikit.richgram, "rich_send", fake_send)
    markup = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔍 Search", callback_data="start_search")
    ]])
    result = run(uikit.send(
        object(), 123, "<h3>🔍 Results</h3>", reply_markup=markup,
    ))
    assert result == "sent"
    delivered = captured["kwargs"]["reply_markup"].inline_keyboard[0][0]
    assert delivered.text == "Search"
    assert delivered.icon_custom_emoji_id == ui.emoji.id("🔍")
    assert delivered.callback_data == "start_search"
    assert "<tg-emoji" in captured["html"]


def test_delivery_retries_with_standard_buttons_after_custom_emoji_failure(monkeypatch):
    calls = []

    async def fake_send(client, chat_id, html_text, **kwargs):
        markup = kwargs["reply_markup"]
        button = markup.inline_keyboard[0][0]
        calls.append((button.text, button.icon_custom_emoji_id))
        if button.icon_custom_emoji_id is not None:
            return None
        return "standard-sent"

    monkeypatch.setattr(uikit.richgram, "rich_send", fake_send)
    markup = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔍 Search", callback_data="start_search")
    ]])
    result = run(uikit.send(
        object(), 123, "<h3>Results</h3>", reply_markup=markup,
    ))
    assert result == "standard-sent"
    assert calls == [("Search", "123456"), ("🔍 Search", None)]


def test_progress_card_labels_done_and_remaining_values():
    card = uikit.progress_panel(
        "<b>Episode</b>", 42, "1 MB/s", "10s", "2 MB", "3 MB",
    )
    assert "Done / remaining" in card
    assert "42.0%" in card
