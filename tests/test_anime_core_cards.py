"""Anime-core replies in commands.py: /anime info, /nextep, /history button.

MOCK: AniList (TextEditor), the airing schedule, and the Telegram client are
stubs. uikit.reply/edit are recorders. No network, no MongoDB.
Regression: AniList titles, genres and episode names went into HTML unescaped,
and a missing score printed as "None/100".
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from animedl.telegram.plugins import commands


class _Client:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append(text)
        return SimpleNamespace(id=1)

    async def send_photo(self, chat_id, photo, caption=None, **kwargs):
        self.sent.append(caption)
        return SimpleNamespace(id=2)


@pytest.fixture
def cards(monkeypatch):
    shown = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        shown.append(html_text)
        return SimpleNamespace(delete=_noop, id=9)

    async def fake_edit(target, html_text, client=None, **kwargs):
        shown.append(html_text)
        return target

    async def _noop():
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    return shown


def _msg(text):
    return SimpleNamespace(
        text=text, chat=SimpleNamespace(id=1),
        from_user=SimpleNamespace(id=7, first_name="U"),
    )


class _FakeEditor:
    adata = {}

    def __init__(self, name):
        self.name = name

    async def load_anilist(self):
        return None

    async def get_poster(self):
        return None


def _use_anilist(monkeypatch, adata):
    class Editor(_FakeEditor):
        pass
    Editor.adata = adata
    import animedl.core.anilist as anilist
    monkeypatch.setattr(anilist, "TextEditor", Editor)


def test_anime_usage_card(cards):
    client = _Client()
    asyncio.run(commands.handle_anime_info(client, _msg("/anime")))
    assert "/anime solo leveling" in cards[-1]
    assert client.sent == []


def test_anime_info_escapes_every_anilist_field(cards, monkeypatch):
    _use_anilist(monkeypatch, {
        "title": {"romaji": "Tom & Jerry <b>x</b>"},
        "averageScore": 80,
        "episodes": 12,
        "status": "FINISHED",
        "genres": ["<i>Action</i>", "Drama & Comedy"],
        "description": "<p>An <script>bad</script> show & more</p>",
        "season": "SPRING",
        "seasonYear": 2020,
    })
    client = _Client()
    asyncio.run(commands.handle_anime_info(client, _msg("/anime tom and jerry")))
    caption = client.sent[-1]
    assert "Tom &amp; Jerry &lt;b&gt;x&lt;/b&gt;" in caption
    assert "&lt;i&gt;Action&lt;/i&gt;" in caption
    assert "Drama &amp; Comedy" in caption
    # Description tags are stripped before display; the text around them stays escaped.
    assert "<script" not in caption
    assert "show &amp; more" in caption
    assert "<b>x</b>" not in caption


def test_anime_info_missing_score_is_not_none(cards, monkeypatch):
    _use_anilist(monkeypatch, {"title": {"romaji": "Show"}, "episodes": None,
                               "status": "RELEASING", "genres": []})
    client = _Client()
    asyncio.run(commands.handle_anime_info(client, _msg("/anime show")))
    caption = client.sent[-1]
    assert "None/100" not in caption
    assert "N/A" in caption
    assert "Ongoing" in caption


def test_anime_info_caption_fits_photo_limit(cards, monkeypatch):
    _use_anilist(monkeypatch, {"title": {"romaji": "Long"}, "averageScore": 50,
                               "episodes": 1, "status": "FINISHED",
                               "genres": ["x"], "description": "y" * 5000})
    client = _Client()
    asyncio.run(commands.handle_anime_info(client, _msg("/anime long")))
    assert len(client.sent[-1]) <= 1024


def test_anime_not_found_is_a_card(cards, monkeypatch):
    _use_anilist(monkeypatch, {})
    client = _Client()
    asyncio.run(commands.handle_anime_info(client, _msg("/anime nothing")))
    assert "No anime found" in cards[-1]
    assert client.sent == []


def test_nextep_usage_is_a_card(cards):
    client = _Client()
    asyncio.run(commands.handle_nextep(client, _msg("/nextep")))
    assert "/nextep one piece" in cards[-1]
    assert "<blockquote>⏰" not in cards[-1]


def test_nextep_escapes_the_title(cards, monkeypatch):
    import animedl.core.airschedule as airschedule
    monkeypatch.setattr(airschedule, "lookup", lambda q: [{
        "title": "A <b>bold</b> & title", "jpn": "J", "status": "Airing",
        "next_sub_ep": 3, "sub_countdown": "1d", "next_dub_ep": None,
    }])
    asyncio.run(commands.handle_nextep(_Client(), _msg("/nextep x")))
    final = cards[-1]
    assert "A &lt;b&gt;bold&lt;/b&gt; &amp; title" in final
    assert "<b>bold</b>" not in final


def test_history_clear_button_is_plain_text(cards, monkeypatch):
    class Db:
        async def get_history(self, uid):
            return [{"title": "Show", "ep": "2", "next": "u"}]
    monkeypatch.setattr(commands, "db", Db())
    captured = {}

    async def fake_reply(message, html_text, client=None, reply_markup=None, **kwargs):
        captured["markup"] = reply_markup
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    asyncio.run(commands.handle_history(_Client(), _msg("/history")))
    clear = [b for row in captured["markup"].inline_keyboard for b in row
             if b.callback_data == "wclear"]
    assert len(clear) == 1
    # The leading emoji becomes the premium icon; the visible label is the text.
    assert clear[0].text == "Clear history"
    assert clear[0].icon_custom_emoji_id
    assert "ᴄʟᴇᴀʀ" not in clear[0].text
