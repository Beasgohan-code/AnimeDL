"""Start/stop lifecycle cards: Telegram-safe HTML and real settings only."""

import re

from animedl.telegram import lifecycle

ALLOWED = {"b", "i", "code", "blockquote", "a"}


def _tags(text):
    return set(re.findall(r"<\s*/?\s*([a-zA-Z0-9]+)", text))


def test_online_card_uses_only_telegram_html_tags():
    text = lifecycle.online_text("7.21.0", keepalive_enabled=True)
    assert _tags(text) <= ALLOWED
    assert "v7.21.0" in text and "Bot online" in text


def test_keepalive_line_reflects_the_setting():
    assert "Keep-alive: <b>active</b>" in lifecycle.online_text("1", keepalive_enabled=True)
    assert "Keep-alive: <b>off</b>" in lifecycle.online_text("1", keepalive_enabled=False)


def test_stopped_card_shows_uptime_and_no_false_restart_claim():
    text = lifecycle.stopped_text("7.21.0", 61)
    assert _tags(text) <= ALLOWED
    assert "Uptime: <b>61 min</b>" in text
    assert "may restart or sleep" in text


def test_values_are_escaped():
    text = lifecycle.online_text("<script>", keepalive_enabled=True)
    assert "<script>" not in text and "&lt;script&gt;" in text


def test_dashboard_button_only_when_url_is_set():
    assert lifecycle.dashboard_markup(None) is None
    markup = lifecycle.dashboard_markup("https://example.invalid/dashboard")
    button = markup.inline_keyboard[0][0]
    assert button.url == "https://example.invalid/dashboard"
