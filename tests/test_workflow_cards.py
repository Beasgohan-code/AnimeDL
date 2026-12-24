"""Search → Ready → Downloading workflow cards and the Cancel path."""

import asyncio
import time
from types import SimpleNamespace

from animedl.core import cancel
from animedl.telegram import workflow


def _callbacks(markup):
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if getattr(button, "callback_data", None)
    ]


def test_cancel_registry_is_owner_scoped_and_one_shot():
    token = cancel.new_token(owner_id=111)
    try:
        assert cancel.request_cancel(token.token_id, 999) == "forbidden"
        assert not token.cancelled
        assert cancel.request_cancel(token.token_id, 111) == "ok"
        assert token.cancelled
    finally:
        cancel.release(token)
    assert cancel.request_cancel(token.token_id, 111) == "gone"


def test_owner_may_cancel_any_transfer():
    token = cancel.new_token(owner_id=5)
    try:
        assert cancel.request_cancel(token.token_id, 1, is_owner=True) == "ok"
    finally:
        cancel.release(token)


def test_download_cancelled_escapes_provider_exception_handlers():
    # Provider fallbacks use ``except Exception``; cancel must not be caught.
    assert issubclass(cancel.DownloadCancelled, BaseException)
    assert not issubclass(cancel.DownloadCancelled, Exception)


def test_check_raises_only_for_a_cancelled_bound_token():
    token = cancel.new_token(owner_id=1)
    try:
        cancel.bind(token)
        cancel.check()  # not cancelled yet: no-op
        token.cancel()
        try:
            cancel.check()
        except cancel.DownloadCancelled:
            pass
        else:  # pragma: no cover
            raise AssertionError("cancelled token did not raise")
    finally:
        cancel.bind(None)
        cancel.release(token)


def test_cancel_callback_data_fits_telegram_limit():
    token = cancel.new_token(owner_id=1)
    try:
        markup = workflow.cancel_keyboard(token.token_id)
        data = _callbacks(markup)
        assert data == [f"dlcancel_{token.token_id}"]
        assert all(len(item.encode()) <= 64 for item in data)
    finally:
        cancel.release(token)


def test_ready_keyboard_offers_start_and_change():
    assert _callbacks(workflow.ready_keyboard("720", 3)) == ["go_720_3", "ep_3"]


def test_live_bar_is_ten_segments_and_clamped():
    assert workflow.live_bar(0) == "▱" * 10
    assert workflow.live_bar(13.9) == "▰" + "▱" * 9
    assert workflow.live_bar(250) == "▰" * 10
    assert workflow.live_bar(-5) == "▱" * 10


def test_size_and_quality_labels():
    assert workflow.size_text("56.5MiB") == "56.50 MiB"
    assert workflow.size_text("") == "—"
    assert workflow.quality_label("720") == "720p"
    assert workflow.quality_label("auto") == "Auto (best)"
    assert workflow.quality_label("all") == "All qualities"


def test_transfer_body_shows_real_values_and_active_stage_only():
    body = workflow.transfer_body("Black Clover 01", 13.9, "15.42 MiB/s", "56.5MiB", "405.4MiB", eta="22s")
    assert "56.50 MiB of 405.40 MiB" in body
    assert "⚡ 15.42 MiB/s · ⏳ 22s left" in body
    assert "<b>⬇️ Downloading</b>" in body
    assert "Decrypt" not in body and "Merging" not in body


def test_ready_body_does_not_invent_language_or_audio():
    body = workflow.ready_body("Black Clover", "Episode 1", "720")
    assert "720p" in body and "Episode 1" in body
    assert "English" not in body and "Subtitle" not in body


def test_cancelled_worker_publishes_one_cancelled_card_and_no_upload(monkeypatch):
    from animedl.telegram import download

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            # The user pressed Cancel while the engine was running.
            cancel.current().cancel()
            cancel.check()
            return True  # pragma: no cover - never reached

    class Status:
        id = 7
        chat = SimpleNamespace(id=10)

    calls = []

    async def fake_show(client, target, text, *, edit=True, title="📥 Download", markup=None):
        calls.append((title, markup is not None))
        return Status()

    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(download, "_show_download_status", fake_show)
    uploaded, _ = asyncio.run(download._handle_download(
        object(), SimpleNamespace(chat=SimpleNamespace(id=10)),
        "https://example.invalid/episode", Status(), quality="720", chat_id=10,
    ))
    titles = [title for title, _ in calls]
    assert "⛔ Cancelled" in titles
    assert "📥 Download complete" not in titles
    assert not uploaded
    # The live Cancel keyboard was never attached to the final card.
    assert calls[-1] == ("⛔ Cancelled", False)


def test_quality_tap_shows_ready_card_and_does_not_start_download(monkeypatch):
    from animedl.telegram.plugins.callbacks import download as cb
    from animedl.core.state import user_episodes

    shown = []

    async def fake_fsub(client, user_id):
        return True

    async def fake_show(client, target, text, markup=None, **kwargs):
        shown.append((text, markup))
        return target

    async def fake_adult(user_id):
        return False

    class Query:
        data = "dl_720_0"
        from_user = SimpleNamespace(id=42)
        message = SimpleNamespace(chat=SimpleNamespace(id=42))
        answered = []

        async def answer(self, *args, **kwargs):
            self.answered.append(args)

    monkeypatch.setattr(cb, "check_fsub", fake_fsub)
    monkeypatch.setattr(cb, "show_card", fake_show)
    monkeypatch.setattr(cb, "adult_allowed", fake_adult)
    user_episodes[42] = {
        "anime_title": "Black Clover",
        "episodes": [{"url": "https://example.invalid/ep1", "number": 1}],
    }
    started = []

    async def fake_handle(*args, **kwargs):
        started.append(args)
        return [], None

    monkeypatch.setattr(cb, "_handle_download", fake_handle)
    try:
        query = Query()
        asyncio.run(cb.on_quality_pick(object(), query))
        assert started == []
        assert len(shown) == 1
        text, markup = shown[0]
        assert "Ready to download" in text and "Black Clover" in text
        assert "720p" in text and "Episode 1" in text
        assert _callbacks(markup) == ["go_720_0", "ep_0"]
    finally:
        user_episodes.pop(42, None)


def test_cancel_handler_maps_result_to_alert(monkeypatch):
    from animedl.telegram.plugins.callbacks import download as cb

    class Query:
        from_user = SimpleNamespace(id=7)

        def __init__(self, data):
            self.data = data
            self.alerts = []

        async def answer(self, text, show_alert=False):
            self.alerts.append((text, show_alert))

    token = cancel.new_token(owner_id=7)
    try:
        query = Query(f"dlcancel_{token.token_id}")
        asyncio.run(cb.on_download_cancel(object(), query))
        assert token.cancelled
        assert query.alerts[0][1] is False
        other = Query(f"dlcancel_{token.token_id}")
        other.from_user = SimpleNamespace(id=8)
        asyncio.run(cb.on_download_cancel(object(), other))
        assert other.alerts[0][1] is True
    finally:
        cancel.release(token)


def test_failure_card_shows_the_real_error_escaped():
    from animedl.telegram.plugins.callbacks.download import _failure_card_html

    card = _failure_card_html("HTTP 403 <Forbidden>")
    assert "HTTP 403 &lt;Forbidden&gt;" in card
    assert "Try another quality" in card
    generic = _failure_card_html(None)
    assert "Download failed" in generic and "HTTP" not in generic


def test_no_file_result_carries_the_real_error(monkeypatch):
    from animedl.telegram import download

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            return False

    class Status:
        id = 7
        chat = SimpleNamespace(id=10)

    async def fake_show(client, target, text, *, edit=True, title="📥 Download", markup=None):
        return Status()

    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(download, "_show_download_status", fake_show)
    uploaded, _ = asyncio.run(download._handle_download(
        object(), SimpleNamespace(chat=SimpleNamespace(id=10)),
        "https://example.invalid/episode", Status(), quality="720", chat_id=10,
    ))
    assert not uploaded
    assert uploaded.error == "Downloader did not produce a file"
