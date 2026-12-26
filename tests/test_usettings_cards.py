"""/usettings: grouped card, escaping, and every button has a live handler.

The coverage test dispatches each callback through the module's real registered
filters, so a button without a handler fails here instead of silently in chat.
MOCK: no database, no Telegram. Prefs are passed in directly.
"""

import asyncio
from types import SimpleNamespace

import pytest

from animedl.telegram.plugins import usettings as us


def _prefs(premium=False, nsfw=False, **media_over):
    media = us._default_media()
    media.update(media_over)
    return {"nsfw": nsfw, "premium": premium, "until": "2027-01-01",
            "source": "all", "mapping": True, "media": media}


VARIANTS = [
    _prefs(),
    _prefs(premium=True, nsfw=True),
    _prefs(premium=True, nsfw=False, video_out="mkv", metadata_enabled=False, file_picture_mode="Off"),
    _prefs(premium=False, metadata_caption="<script>x</script>"),
]


def _all_markups():
    markups = []
    for prefs in VARIANTS:
        markups.append(us._settings_markup(prefs))
        markups.append(us._media_markup(prefs))
        markups.append(us._source_markup(prefs))
    return markups


def _callbacks():
    data = set()
    for markup in _all_markups():
        for row in markup.inline_keyboard:
            for btn in row:
                if btn.callback_data:
                    data.add(btn.callback_data)
    data.add("us_close")  # /premium keyboard
    return sorted(data)


def _handlers():
    found = []
    for name in dir(us):
        obj = getattr(us, name)
        if callable(obj) and hasattr(obj, "handlers"):
            for entry in obj.handlers:
                hd = entry[0] if isinstance(entry, tuple) else entry
                found.append(hd)
    return found


def _cq(data):
    """A real CallbackQuery: the regex filter only accepts those."""
    from wzgram.types import CallbackQuery

    cq = CallbackQuery.__new__(CallbackQuery)
    cq.data = data
    cq.from_user = SimpleNamespace(id=1)
    cq.message = SimpleNamespace()
    return cq


def _dispatches(data):
    cq = _cq(data)
    for hd in _handlers():
        if asyncio.run(hd.filters(None, cq)):
            return True
    return False


# --- every button is handled ----------------------------------------------

# /usettings is wired by the shared Settings card, not by this module.
EXTERNAL = {"adl_source_search"}


@pytest.mark.parametrize("data", [c for c in _callbacks() if c not in EXTERNAL])
def test_every_usettings_button_has_a_handler(data):
    assert _dispatches(data), f"no handler for callback {data!r}"


def test_external_button_is_handled_elsewhere():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    hits = [p for p in (root / "animedl").rglob("*.py")
            if 'adl_source_search' in p.read_text(encoding="utf8")
            and "on_callback_query" in p.read_text(encoding="utf8")]
    assert hits, "adl_source_search has no callback handler in the repo"


def test_unknown_callback_is_not_dispatched():
    assert not _dispatches("us_does_not_exist")


# --- grouped card and escaping ---------------------------------------------

def test_card_is_grouped_into_account_media_and_sources():
    body = us._settings_card(_prefs(premium=True, nsfw=True))
    for heading in ("Account", "Media", "Sources"):
        assert heading in body
    assert "🟢 ON" in body  # 18+ shown as on for premium


def test_free_account_sees_premium_lock_not_a_toggle():
    body = us._settings_card(_prefs(premium=False))
    assert "Premium only" in body
    assert "/premium" in body


def test_caption_is_escaped_on_media_card():
    body = us._media_card(_prefs(metadata_caption="<script>alert(1)</script>"))
    assert "<script>" not in body
    assert "&lt;script&gt;" in body


def test_media_card_shows_the_metadata_that_will_be_embedded():
    body = us._media_card(_prefs(metadata_enabled=True, metadata_title="My cut",
                                 metadata_author="Ana<b>"))
    assert "My cut" in body and "Ana" in body
    assert "Ana<b>" not in body and "Ana&lt;b&gt;" in body  # the author text is escaped
