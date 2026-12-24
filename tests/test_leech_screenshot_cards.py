"""Leech /setwm and /screenshot cards.

MOCK: uikit.reply / uikit.edit are recorders. No downloads, no ffmpeg, no Telegram.
Regression: watermark text and file names were put into HTML unescaped.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import screenshot


class _Sent:
    def __init__(self, html):
        self.html = html


@pytest.fixture
def sent(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return _Sent(html_text)

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    screenshot._user_watermarks.clear()
    screenshot._user_locks.clear()
    return captured


def _msg(text, user_id=OWNER, reply_to=None):
    return SimpleNamespace(
        text=text, command=text.split(), chat=SimpleNamespace(id=user_id),
        from_user=SimpleNamespace(id=user_id), reply_to_message=reply_to,
    )


def test_setwm_escapes_watermark_text(sent):
    asyncio.run(screenshot.set_watermark(None, _msg("/setwm <b>me</b> & co")))
    html = sent[-1]
    assert "Watermark Saved" in html
    assert "&lt;b&gt;me&lt;/b&gt; &amp; co" in html
    assert "<b>me</b>" not in html


def test_setwm_stores_the_raw_text(sent):
    asyncio.run(screenshot.set_watermark(None, _msg("/setwm Demo Team", OWNER)))
    assert screenshot._user_watermarks[OWNER] == "Demo Team"


def test_setwm_off_removes_watermark(sent):
    screenshot._user_watermarks[OWNER] = "x"
    asyncio.run(screenshot.set_watermark(None, _msg("/setwm off")))
    assert OWNER not in screenshot._user_watermarks
    assert "Watermark Off" in sent[-1]


def test_setwm_non_owner_is_refused(sent):
    asyncio.run(screenshot.set_watermark(None, _msg("/setwm hi", user_id=12345)))
    assert "Owner Only" in sent[-1]
    assert 12345 not in screenshot._user_watermarks


def test_screenshot_without_reply_shows_usage_card(sent):
    asyncio.run(screenshot.screenshot_command(None, _msg("/screenshot")))
    assert "Screenshots" in sent[-1]
    assert "/screenshot [count]" in sent[-1]


def test_screenshot_unsupported_extension_is_escaped(sent):
    doc = SimpleNamespace(file_name="clip.<b>", file_size=10)
    reply = SimpleNamespace(document=doc, video=None, animation=None)
    asyncio.run(screenshot.screenshot_command(None, _msg("/screenshot", reply_to=reply)))
    html = sent[-1]
    assert "Unsupported File" in html
    assert "&lt;b&gt;" in html
    assert "<b>" not in html.replace("<b>Type</b>", "")
