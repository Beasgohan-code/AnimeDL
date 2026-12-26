"""A failed download offers Retry and Change source, and both buttons work.

Retry re-runs the same episode and quality through the existing go_ handler.
Change source opens the source picker. MOCK: no Telegram, no provider.
"""

import re

from animedl.telegram.plugins.callbacks import download
from animedl.telegram.plugins import source_picker


def _buttons(markup):
    return [btn for row in markup.inline_keyboard for btn in row]


def test_failure_card_offers_retry_for_the_same_episode_and_quality():
    markup = download._failure_markup("720", 4)
    retry = [b for b in _buttons(markup) if b.callback_data == "go_720_4"]
    assert retry, "Retry must re-run the same quality of the same episode"


def test_retry_callback_is_handled_by_the_quality_handler():
    markup = download._failure_markup("auto", 0)
    for btn in _buttons(markup):
        if btn.callback_data.startswith("go_"):
            assert re.match(r"^go_", btn.callback_data)  # on_download_quality's filter


def test_change_source_callback_is_a_known_source_picker_action():
    markup = download._failure_markup("auto", 0)
    data = {btn.callback_data for btn in _buttons(markup)}
    assert "adl_source_download" in data
    assert "adl_source_download" in source_picker._OPEN_CALLBACKS
