"""A download that fails with a specific reason keeps that reason.

The provider engine reports why it failed ("Provider: stream … try another
quality") and then returns False. The worker used to add a generic
"Downloader did not produce a file" after it, which hid the real reason.
MOCK: no provider, no Telegram.
"""

from animedl.telegram.download import _ReasonQueue, _report_missing_file


def _errors(q):
    return [item["error"] for item in list(q.queue) if isinstance(item, dict) and "error" in item]


def test_specific_reason_is_not_overwritten_by_the_generic_message():
    q = _ReasonQueue()
    q.put({"error": "Provider: stream 404 — try another quality/source or retry in a minute."})
    _report_missing_file(False, q)
    assert _errors(q) == ["Provider: stream 404 — try another quality/source or retry in a minute."]


def test_generic_message_still_appears_when_no_reason_was_given():
    q = _ReasonQueue()
    _report_missing_file(False, q)
    assert _errors(q) == ["Downloader did not produce a file"]


def test_success_reports_nothing():
    q = _ReasonQueue()
    _report_missing_file(True, q)
    assert _errors(q) == []


def test_delivered_file_is_never_reported_as_a_failure():
    # A finished file was already handed over. A False return from a sibling
    # variant must not add a failure card on top of the success.
    q = _ReasonQueue()
    q.put({"finished": True, "filename": "ep01.mkv", "title": "Frieren"})
    _report_missing_file(False, q)
    assert _errors(q) == []
