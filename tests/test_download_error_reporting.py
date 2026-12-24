"""A provider's real failure reason must reach the user, not a generic fallback."""
from queue import Queue

from animedl.telegram import download


def test_error_reporting_queue_records_errors_and_passes_items_through():
    q = download._ErrorReportingQueue()
    assert isinstance(q, Queue)
    q.put({"status": "working"})
    q.put({"error": "No stream available on this source."})
    assert q.errors == ["No stream available on this source."]
    assert q.get_nowait() == {"status": "working"}
    assert q.get_nowait() == {"error": "No stream available on this source."}


def test_generic_fallback_is_conditional_on_a_reported_error():
    import inspect
    source = inspect.getsource(download)
    assert "if result is False and not progress_q.errors and not cancel_event.is_set():" in source
    assert "_ErrorReportingQueue(cancel_event)" in source


def test_batch_summary_shows_the_provider_reason():
    errors = [{"episode": "Episode 1", "quality": "auto",
               "error": "AllAnime: HTTP 503 — try another quality/source."}]
    summary = download.batch_error_summary(errors)
    assert "HTTP 503" in summary
    assert "did not produce" not in summary
