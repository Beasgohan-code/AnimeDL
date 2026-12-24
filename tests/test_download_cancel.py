"""❌ Cancel on the live Downloading card."""
import asyncio
import re
import time
from types import SimpleNamespace

from animedl.telegram import download


def test_cancel_signal_is_not_swallowed_by_exception_handlers():
    assert issubclass(download.DownloadCancelled, BaseException)
    assert not issubclass(download.DownloadCancelled, Exception)


def test_request_cancel_checks_owner_and_token_state():
    token, event = download._register_cancel(user_id=42)
    try:
        assert download.request_cancel(token, 99) == "forbidden"
        assert not event.is_set()
        assert download.request_cancel(token, 42) == "ok"
        assert event.is_set()
        assert download.request_cancel(token, None) == "ok"  # owner/admin
    finally:
        download._unregister_cancel(token)
    assert download.request_cancel(token, 42) == "gone"
    assert download.request_cancel("", 42) == "gone"


def test_cancelled_queue_stops_the_worker_on_next_report():
    import threading
    event = threading.Event()
    q = download._ErrorReportingQueue(event)
    q.put({"status": "ok"})
    event.set()
    try:
        q.put({"percent": "10%"})
    except download.DownloadCancelled:
        return
    raise AssertionError("cancelled queue must raise DownloadCancelled")


def test_cancel_button_uses_the_registered_callback_format():
    token, _event = download._register_cancel(user_id=1)
    try:
        markup = download.cancel_keyboard(token)
        assert f"dl_cancel_{token}" in repr(markup) or f"dl_cancel_{token}" in str(markup)
        assert re.fullmatch(r"dl_cancel_[0-9a-f]{8}", f"dl_cancel_{token}")
    finally:
        download._unregister_cancel(token)


def test_only_download_cards_are_cancellable():
    down = download._transfer_progress("Ep", 10, "1 MB/s", "1 MB", "10 MB", cancellable=True)
    up = download._transfer_progress("Ep", 10, "1 MB/s", "1 MB", "10 MB", upload=True, cancellable=True)
    assert down.cancellable and not down.upload
    assert up.upload and not up.cancellable
    assert "📤 Uploading…" in up and "📥 Downloading…" in down


def test_cancel_callback_refuses_other_users_and_accepts_the_starter(monkeypatch):
    from animedl.telegram.plugins.callbacks import download_cancel

    async def not_admin(_uid):
        return False

    monkeypatch.setattr(download_cancel.db, "is_admin", not_admin)
    monkeypatch.setattr(download_cancel.config, "OWNER_ID", 1)
    token, event = download._register_cancel(user_id=42)
    answers = []

    class Query:
        def __init__(self, user_id):
            self.from_user = SimpleNamespace(id=user_id)
            self.data = f"dl_cancel_{token}"

        async def answer(self, text, show_alert=False):
            answers.append((text, show_alert))

    try:
        asyncio.run(download_cancel.cancel_download_callback(None, Query(99)))
        assert not event.is_set()
        assert answers[-1][1] is True
        asyncio.run(download_cancel.cancel_download_callback(None, Query(42)))
        assert event.is_set()
        assert "Cancelling" in answers[-1][0]
    finally:
        download._unregister_cancel(token)


def test_end_to_end_cancel_stops_download_and_shows_cancelled(monkeypatch):
    from animedl.telegram import rich_cards

    class Downloader:
        def __init__(self, progress_queue=None, **kwargs):
            self.progress_queue = progress_queue

        def download_episode(self, *args, **kwargs):
            # A long transfer that reports progress until it is cancelled.
            for step in range(200):
                self.progress_queue.put({
                    "percent": f"{step % 100}%", "title": "Episode",
                    "speed": "1 MB/s", "downloaded": "1 MB", "total": "10 MB",
                })
                time.sleep(0.05)
            return True

    class Status:
        id = 7
        chat = SimpleNamespace(id=10)

    tokens = []
    real_register = download._register_cancel

    def capture(user_id):
        token, event = real_register(user_id)
        tokens.append(token)
        return token, event

    shown = []

    async def fake_rendered(client, target, text, markup=None, *, edit=True, **kwargs):
        shown.append((text, markup))
        if tokens and "Cancelled" not in text and "Downloading" in text and len(shown) == 3:
            download.request_cancel(tokens[0], None)
        return Status()

    monkeypatch.setattr(download, "_register_cancel", capture)
    monkeypatch.setattr(download, "AnimeTVDownloader", Downloader)
    monkeypatch.setattr(rich_cards, "show_card", fake_rendered)
    asyncio.run(download._handle_download(
        object(), SimpleNamespace(chat=SimpleNamespace(id=10)),
        "https://example.invalid/episode", Status(), quality="auto", chat_id=10,
    ))
    assert tokens, "a cancel token should be registered for the transfer"
    live_with_button = [m for _t, m in shown if m is not None]
    assert live_with_button, "the live download card should carry the Cancel button"
    assert any("Cancelled" in text for text, _m in shown)
    assert tokens[0] not in download._CANCEL_REGISTRY
