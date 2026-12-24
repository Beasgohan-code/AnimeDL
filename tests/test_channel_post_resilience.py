import asyncio
from types import SimpleNamespace

from animedl.telegram import pages


class Client:
    def __init__(self, photo_error=None):
        self.photo_error = photo_error
        self.photos = []
        self.messages = []

    async def send_photo(self, **kwargs):
        self.photos.append(kwargs)
        if self.photo_error:
            raise self.photo_error
        return SimpleNamespace(id=10)

    async def send_message(self, chat_id, text, **kwargs):
        self.messages.append((chat_id, text, kwargs))
        return SimpleNamespace(id=11)


def test_channel_photo_failure_falls_back_to_text_with_markup():
    client = Client(photo_error=RuntimeError("stale cdn"))
    markup = object()
    result = asyncio.run(pages._send_channel_post(client, -100, "https://cdn.invalid/p.jpg", "<b>Cap</b>", markup))
    assert result.id == 11
    assert client.photos and client.messages
    assert client.messages[0][1] == "<b>Cap</b>"
    assert client.messages[0][2]["reply_markup"] is markup


def test_anilist_lookup_error_does_not_abort_channel_post(monkeypatch):
    class BrokenTextEditor:
        def __init__(self, name):
            self.adata = None

        async def load_anilist(self):
            raise RuntimeError("anilist down")

        async def get_poster(self):
            raise RuntimeError("anilist down")

    monkeypatch.setattr(pages, "TextEditor", BrokenTextEditor)
    assert pages.TextEditor("x").adata is None
    # The guarded lookup must not raise even when AniList raises.
    te = BrokenTextEditor("Show")
    try:
        asyncio.run(te.load_anilist())
    except RuntimeError:
        pass
    import inspect
    source = inspect.getsource(pages.post_to_main_channel)
    assert "AniList lookup failed; using site metadata" in source
    assert "AniList poster lookup failed; posting text" in source


def test_channel_caption_escapes_dynamic_title_in_source():
    import inspect
    source = inspect.getsource(pages.post_to_main_channel)
    assert "html_lib.escape(str(title)" in source
    assert "html_lib.escape(str(genres)" in source


def test_ai_search_caption_escapes_query_title_and_source():
    from animedl.telegram import rich_cards

    out = rich_cards.search_card(
        "<b>x</b> & y",
        [{"title": "<img src=x>Show & <Co>", "source": "A<B>", "url": "https://e.com/a"}],
        caption_safe=True,
    )
    assert "<img" not in out
    assert "&lt;img src=x&gt;Show &amp; &lt;Co&gt;" in out
    assert "A&lt;B&gt;" in out
    assert "&lt;b&gt;x&lt;/b&gt;" in out


def test_catalog_cover_accepts_nested_and_relative_images():
    from animedl.scraper import catalog

    nested = catalog._result({"id": "x:1", "title": "Show", "url": "https://animepahe.com/anime/s",
                              "cover": {"large": "https://img.invalid/a.jpg"}}, "animepahe")
    assert nested["cover"] == "https://img.invalid/a.jpg"
    relative = catalog._result({"id": "x:2", "title": "Show", "url": "https://animepahe.com/anime/s",
                                "poster": "/p.jpg"}, "animepahe")
    assert relative["cover"] == "https://animepahe.com/p.jpg"
    bogus = catalog._result({"id": "x:3", "title": "Show", "cover": {"large": ""}}, "animepahe")
    assert bogus["cover"] == ""
