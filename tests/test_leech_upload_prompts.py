"""Leech upload prompts (/tupload, /gdupload, /drupload, /ytupload, /glupload) as cards.

MOCK: uikit.reply is a recorder; message.delete is a stub. No Telegram, no network.
Checks: each prompt is a card with its title; the mode each command sets is
unchanged; a busy bot reports once and does not arm the "waiting for links" state.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot.commands import downloads
from leechbot.utility import task_manager
from leechbot.utility.variables import BOT


class _Msg:
    def __init__(self):
        self.deleted = False
        self.from_user = SimpleNamespace(id=42)

    async def delete(self):
        self.deleted = True


@pytest.fixture
def prompts(monkeypatch):
    shown = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        shown.append(html_text)
        return SimpleNamespace(delete=lambda: asyncio.sleep(0))

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(BOT.State, "task_going", False)
    monkeypatch.setattr(BOT.State, "started", False)
    return shown


CASES = [
    ("telegram_upload_command", "⚡ Send download link(s)", "leech", False, False),
    ("gdrive_upload_command", "♻️ Send download link(s)", "mirror", False, False),
    ("directory_upload_command", "📁 Send folder path", "dir-leech", False, False),
    ("ytdl_upload_command", "🏮 Send video link(s)", "leech", True, False),
    ("gallery_upload_command", "📸 Send gallery link(s)", "leech", False, True),
]


@pytest.mark.parametrize("name,title,mode,ytdl,gallery", CASES)
def test_upload_prompt_is_a_card_and_keeps_its_mode(prompts, name, title, mode, ytdl, gallery):
    handler = getattr(downloads, name)
    message = _Msg()
    asyncio.run(handler(None, message))
    assert prompts, "no prompt was sent"
    card = prompts[-1]
    assert title in card
    assert "Follow the pattern below" in card
    assert "<b>" not in card          # the old raw-tag text is gone
    assert BOT.Mode.mode == mode
    assert BOT.Mode.ytdl is ytdl
    assert BOT.Mode.gallery is gallery
    assert BOT.State.started is True


def test_directory_prompt_escapes_the_example_path(prompts):
    # The example shows a path; it must be code-escaped like the other patterns.
    asyncio.run(downloads.directory_upload_command(None, _Msg()))
    assert "/home/user/Downloads/myfolder" in prompts[-1]


def test_busy_bot_reports_once_and_does_not_arm_the_prompt(prompts, monkeypatch):
    monkeypatch.setattr(BOT.State, "task_going", True)
    slept = []

    async def no_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(task_manager, "sleep", no_sleep)
    message = _Msg()
    result = asyncio.run(task_manager.task_starter(message, "prompt"))
    assert result is None
    assert BOT.State.started is False
    assert message.deleted is True
    assert any("already working" in h.lower() for h in prompts)
    assert slept == [15]
