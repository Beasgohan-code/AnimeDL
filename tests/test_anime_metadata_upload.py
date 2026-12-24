"""Regressions for provider artwork and container-aware anime delivery."""
import asyncio
import base64
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "")
os.environ.setdefault("WEB_URL", "https://example.invalid")


def test_provider_details_normalize_episodes_and_keep_metadata(monkeypatch):
    import anime_sources
    from anime_sources.base import Episode

    class Provider:
        name = "Test source"

        def get_series(self, anime_id):
            return {
                "title": "Full series title",
                "cover": "https://img.example/series.jpg",
                "description": "Full synopsis",
                "episodes": [Episode(number="1", url="test://show/1", title="Pilot")],
            }

        def episodes(self, anime_id):
            raise AssertionError("the series episode list should be reused")

    monkeypatch.setattr(anime_sources, "get_provider", lambda provider_id: Provider())
    info = anime_sources.get_provider_details(
        "test", "show", title="Search title", cover="https://img.example/search.jpg"
    )
    assert info["title"] == "Full series title"
    assert info["cover"] == "https://img.example/series.jpg"
    assert info["description"] == "Full synopsis"
    assert info["episodes"] == [{
        "title": "Pilot", "number": "1", "url": "test://show/1",
        "type": "Test source",
    }]


def test_anilist_cover_image_is_exposed_as_cover():
    from animedl.core.result_details import normalize_result

    row = normalize_result({"id": "1", "coverImage": {"large": "https://img.example/a.jpg"}})
    assert row["cover"] == "https://img.example/a.jpg"
    nested = normalize_result({"id": "2", "cover": {"medium": "https://img.example/b.jpg"}})
    assert nested["cover"] == "https://img.example/b.jpg"


def test_search_provider_resolves_relative_cover_and_canonical_url(monkeypatch):
    import anime_sources
    from anime_sources.base import SearchResult

    class Provider:
        id = "relative"
        name = "Relative source"
        BASE = "https://provider.example"

        def search(self, query):
            return [SearchResult(
                id="show", title="Show", provider=self.id,
                cover="/covers/show.jpg", url="/watch/show",
            )]

    monkeypatch.setattr(anime_sources, "get_provider", lambda provider_id: Provider())
    monkeypatch.setattr(anime_sources, "breaker_open", lambda provider_id: False)
    rows = anime_sources.search_provider("relative", "show")
    assert rows[0]["cover"] == "https://provider.example/covers/show.jpg"
    assert rows[0]["url"] == "https://provider.example/watch/show"


def test_frame_extraction_uses_real_ffmpeg_output(tmp_path, monkeypatch):
    from animedl.core import images

    source = tmp_path / "episode.mkv"
    source.write_bytes(b"video")
    monkeypatch.setattr(images, "_ffmpeg_executable", lambda: "/mock/ffmpeg")
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b"jpeg-frame")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(images.subprocess, "run", run)
    frame = images.extract_video_frame(str(source), duration=24)
    assert frame is not None
    assert Path(frame).read_bytes() == b"jpeg-frame"
    assert "-vframes" in commands[0]
    assert commands[0][commands[0].index("-ss") + 1] == "2.40"
    Path(frame).unlink()


def test_cover_download_rejects_html_and_accepts_real_png(monkeypatch, tmp_path):
    from animedl.core import images

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )

    class Response:
        headers = {"Content-Type": "image/png"}
        content = png

        def raise_for_status(self):
            return None

    monkeypatch.setattr(images.requests, "get", lambda *args, **kwargs: Response())
    downloaded = images.download_image("https://img.example/cover.png")
    assert downloaded is not None
    assert Path(downloaded).read_bytes() == png
    Path(downloaded).unlink()

    class HtmlResponse(Response):
        headers = {"Content-Type": "text/html"}
        content = b"<html>not an image</html>"

    monkeypatch.setattr(images.requests, "get", lambda *args, **kwargs: HtmlResponse())
    assert images.download_image("https://img.example/broken.png") is None


def test_details_photo_uses_provider_cover_and_replaces_old_card(monkeypatch):
    from animedl.telegram import rich_cards

    class Message:
        id = 7
        chat = SimpleNamespace(id=10)
        photo = None
        caption = None

        def __init__(self):
            self.deleted = False

        async def delete(self):
            self.deleted = True

    class Query:
        data = "anime_details_ix_0"

        def __init__(self):
            self.message = Message()
            self.from_user = SimpleNamespace(id=42)

    class Client:
        def __init__(self):
            self.photos = []

        async def send_photo(self, chat_id, **kwargs):
            self.photos.append((chat_id, kwargs))
            return SimpleNamespace(id=8, chat=SimpleNamespace(id=chat_id))

    query = Query()
    client = Client()
    sent = asyncio.run(rich_cards.show_card(
        client, query, "<b>Details</b>", picture="https://img.example/cover.jpg",
    ))
    assert sent.id == 8
    assert client.photos[0][1]["photo"] == "https://img.example/cover.jpg"
    assert query.message.deleted


class _Status:
    id = 7
    photo = None
    caption = None

    def __init__(self):
        self.chat = SimpleNamespace(id=10)
        self.edits = []

    async def edit_text(self, text, **kwargs):
        self.edits.append(text)
        return self


class _Client:
    def __init__(self):
        self.videos = []
        self.documents = []

    async def send_video(self, chat_id, **kwargs):
        assert Path(kwargs["video"]).exists()
        if kwargs.get("thumb"):
            assert Path(kwargs["thumb"]).exists()
        self.videos.append((chat_id, kwargs))
        return SimpleNamespace(
            id=99, caption=kwargs.get("caption", ""), chat=SimpleNamespace(id=chat_id),
            document=None, video=SimpleNamespace(file_name=kwargs.get("file_name")),
        )

    async def send_document(self, chat_id, **kwargs):
        assert Path(kwargs["document"]).exists()
        self.documents.append((chat_id, kwargs))
        return SimpleNamespace(
            id=100, caption=kwargs.get("caption", ""), chat=SimpleNamespace(id=chat_id),
            document=SimpleNamespace(file_name=kwargs.get("file_name")), video=None,
        )

    async def get_chat(self, chat_id):
        return SimpleNamespace(type="channel", title="Target")


async def _show_card(client, target, card, markup=None, *, picture=None, edit=False):
    return target


def _run_anime_upload(monkeypatch, tmp_path, source_name, saved, *, video_fails=False):
    import leechbot.utility  # noqa: F401
    from animedl.telegram import download, rich_cards
    from animedl.core import images
    from leechbot.utility import converters, preferences

    source = tmp_path / source_name
    source.write_bytes(b"video")
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            self.progress_queue.put({
                "finished": True, "filename": str(source), "title": "Episode <1>",
            })
            return True

    async def load_preferences(user_id, *, apply=True, reset=False):
        return dict(saved)

    async def convert(filename, **kwargs):
        return filename

    async def remux(filename, target):
        # The test double represents a successful container remux.
        output = Path(filename).with_suffix(f".{target}")
        output.write_bytes(b"remuxed")
        return str(output)

    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(download, "_remux_video", remux)
    monkeypatch.setattr(rich_cards, "show_card", _show_card)
    monkeypatch.setattr(preferences, "load_preferences", load_preferences)
    monkeypatch.setattr(converters, "videoConverter", convert)
    monkeypatch.setattr(converters, "metadataConverter", convert)
    monkeypatch.setattr(images, "probe_video", lambda filename: {
        "duration": 12, "width": 640, "height": 360,
    })
    monkeypatch.setattr(images, "extract_video_frame", lambda *args, **kwargs: str(frame))

    client = _Client()
    if video_fails:
        async def fail_video(chat_id, **kwargs):
            raise RuntimeError("unsupported video")
        client.send_video = fail_video
    status = _Status()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=10), from_user=SimpleNamespace(id=42),
    )
    messages, _ = asyncio.run(download.__handle_download_internal(
        client, message, "allanime://show/1", status,
        False, "auto", 10, None, None, None, 10, None, False,
        request_user_id=42, thumbnail="https://img.example/cover.jpg",
    ))
    return client, messages


def test_transport_streams_reach_video_upload_pipeline():
    from animedl.core.utils import is_video_file

    assert is_video_file("episode.ts")
    assert is_video_file("episode.m2ts")
    assert not is_video_file("episode.srt")


def test_remux_failure_preserves_original_container(tmp_path, monkeypatch):
    from animedl.telegram import download
    import anime_sources.subtitles as subtitles

    source = tmp_path / "episode.mkv"
    source.write_bytes(b"original-mkv")
    monkeypatch.setattr(subtitles, "find_ffmpeg", lambda: "/mock/ffmpeg")

    def fail(command, **kwargs):
        Path(command[-1]).write_bytes(b"partial")
        return SimpleNamespace(returncode=1, stderr="mux failed")

    # _remux_video imports subprocess locally; patch the shared module used by
    # asyncio.to_thread as well.
    import subprocess
    monkeypatch.setattr(subprocess, "run", fail)
    result = asyncio.run(download._remux_video(str(source), "mp4"))
    assert result == str(source)
    assert source.read_bytes() == b"original-mkv"
    assert not list(tmp_path.glob("*.mp4"))


def test_mp4_media_upload_uses_video_and_real_frame(monkeypatch, tmp_path):
    client, messages = _run_anime_upload(monkeypatch, tmp_path, "episode.mp4", {
        "stream_upload": "media", "video_out": "mp4", "convert_video": "No",
        "file_picture_mode": "Auto", "metadata_enabled": False,
    })
    assert len(messages) == 1
    assert len(client.videos) == 1
    assert not client.documents
    kwargs = client.videos[0][1]
    assert kwargs["duration"] == 12
    assert kwargs["width"] == 640
    assert kwargs["thumb"].endswith("frame.jpg")
    assert kwargs["caption"] == "Episode &lt;1&gt;"


def test_mkv_and_explicit_document_stay_documents(monkeypatch, tmp_path):
    client, _ = _run_anime_upload(monkeypatch, tmp_path, "episode.mkv", {
        "stream_upload": "media", "video_out": "mkv", "convert_video": "No",
        "file_picture_mode": "Off", "metadata_enabled": False,
    })
    assert len(client.documents) == 1
    assert not client.videos
    assert client.documents[0][1]["thumb"] is None
    assert client.documents[0][1]["document"].endswith(".mkv")

    client, _ = _run_anime_upload(monkeypatch, tmp_path, "episode.mp4", {
        "stream_upload": "document", "video_out": "mp4", "convert_video": "No",
        "file_picture_mode": "Off", "metadata_enabled": False,
    })
    assert len(client.documents) == 1
    assert not client.videos


def test_mp4_preference_remuxes_mkv_and_video_failure_falls_back(monkeypatch, tmp_path):
    client, _ = _run_anime_upload(monkeypatch, tmp_path, "episode.mkv", {
        "stream_upload": "media", "video_out": "mp4", "convert_video": "Yes",
        "file_picture_mode": "Off", "metadata_enabled": False,
    })
    assert len(client.videos) == 1
    assert client.videos[0][1]["video"].endswith(".mp4")
    assert not client.documents

    client, _ = _run_anime_upload(
        monkeypatch, tmp_path, "episode.mp4", {
            "stream_upload": "media", "video_out": "mp4", "convert_video": "No",
            "file_picture_mode": "Off", "metadata_enabled": False,
        }, video_fails=True,
    )
    assert not client.videos
    assert len(client.documents) == 1


def test_channel_title_uses_default_caption_and_media_file_name():
    from animedl.telegram.pages import _title_from_upload

    document = SimpleNamespace(
        caption="Episode &lt;1&gt;",
        document=SimpleNamespace(file_name="Episode <1>.mkv"),
        video=None,
    )
    assert _title_from_upload(document) == "Episode <1>"

    video = SimpleNamespace(
        caption="",
        document=None,
        video=SimpleNamespace(
            file_name="[S1 - E2] Show &amp; More [720p].mp4"
        ),
    )
    assert _title_from_upload(video) == "Show & More"


def test_anilist_poster_never_invents_a_numeric_image_url():
    from animedl.core.anilist import TextEditor

    editor = TextEditor("Example")
    editor.adata = {"id": 12345}
    assert asyncio.run(editor.get_poster()) is None
    editor.adata = {"coverImage": {"large": "https://img.example/real.jpg"}}
    assert asyncio.run(editor.get_poster()) == "https://img.example/real.jpg"


def test_channel_post_falls_back_to_text_without_poster():
    from animedl.telegram.pages import _send_channel_post

    class Client:
        def __init__(self):
            self.messages = []
            self.photos = []

        async def send_photo(self, **kwargs):
            self.photos.append(kwargs)
            raise RuntimeError("no artwork")

        async def send_message(self, chat_id, text, **kwargs):
            self.messages.append((chat_id, text, kwargs))
            return SimpleNamespace(id=1)

    client = Client()
    asyncio.run(_send_channel_post(client, 10, None, "<b>Episode</b>", None))
    assert not client.photos
    assert client.messages[0][1] == "<b>Episode</b>"


def test_provider_object_details_keep_nested_metadata(monkeypatch):
    import anime_sources
    from anime_sources.base import Episode

    class Details:
        def __init__(self):
            self.title = "Object title"
            self.coverImage = {"large": "https://img.example/object.jpg"}
            self.description = "Object synopsis"
            self.url = "/watch/object"
            self.episodes = [Episode(number="1", url="object://1", title="Pilot")]

    class Provider:
        name = "Object source"
        BASE = "https://provider.example"

        def get_series(self, anime_id):
            return Details()

        def episodes(self, anime_id):
            raise AssertionError("the object episode list should be reused")

    monkeypatch.setattr(anime_sources, "get_provider", lambda provider_id: Provider())
    info = anime_sources.get_provider_details("object", "show")
    assert info["description"] == "Object synopsis"
    assert info["cover"] == "https://img.example/object.jpg"
    assert info["url"] == "https://provider.example/watch/object"
    assert info["episodes"][0]["number"] == "1"


def test_animepahe_search_and_series_use_primary_canonical_site(monkeypatch):
    from anime_sources.animepahe import AnimePaheSource

    source = AnimePaheSource()

    class Response:
        status_code = 200

        def json(self):
            return {"data": [{
                "session": "show-session", "title": "Show", "poster": "/poster.jpg",
            }]}

    monkeypatch.setattr(source, "_get", lambda *args, **kwargs: Response())
    rows = source.search("Show")
    assert rows[0].url == "https://animepahe.com/anime/show-session"
    assert rows[0].cover == "https://animepahe.com/poster.jpg"

    monkeypatch.setattr(source, "_release_page", lambda *args: {
        "data": [{"anime_title": "Show", "poster": "/poster.jpg"}],
    })
    monkeypatch.setattr(source, "_fetch_episodes", lambda anime_id: [])
    info = source.get_series("show-session")
    assert info["url"] == "https://animepahe.com/anime/show-session"


def test_legacy_catalog_animepahe_links_use_primary_site(monkeypatch):
    from animedl.scraper import catalog

    calls = []

    class Response:
        status_code = 200

        def json(self):
            return {"data": [{
                "session": "catalog-session", "title": "Catalog show",
                "poster": "/catalog.jpg", "anime_title": "Catalog show",
                "episode": 1, "episode_session": "episode-1",
            }]}

    def get(url, **kwargs):
        calls.append(url)
        return Response()

    monkeypatch.setattr(catalog.requests, "get", get)
    rows = catalog._pahe_search("Catalog")
    assert rows[0]["url"] == "https://animepahe.com/anime/catalog-session"
    assert rows[0]["cover"] == "https://animepahe.com/catalog.jpg"
    info = catalog._pahe_series("catalog-session")
    assert info["cover"] == "https://animepahe.com/catalog.jpg"
    assert info["episodes"][0]["url"].startswith("https://animepahe.com/play/")
    assert calls and all(url.startswith("https://animepahe.com/") for url in calls)


def test_legacy_markdown_status_values_are_escaped_at_the_producer():
    import inspect
    import animedl.scraper.animetsu as animetsu
    import animedl.scraper.animedltv as animedltv
    import animedl.scraper.base as base

    # Dynamic provider/title text must be escaped before rich-card Markdown
    # conversion; otherwise HTML in a title can break the card.
    assert "html_lib.escape(str(anime_name)" in inspect.getsource(animetsu)
    assert "html_lib.escape(str(final_name)" in inspect.getsource(animedltv)
    assert "html_lib.escape(str(series)" in inspect.getsource(base)
