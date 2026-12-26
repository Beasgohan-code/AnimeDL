"""Owner settings screens are formatted cards, and keep their buttons.

Regression: the owner's settings screens (metadata, video, caption, pictures,
auto-delete, photo, screenshot, prefix/suffix, format, speed, watermark) were
raw bold text. Now each is a uikit card. The static scan also covers
multi-line calls, which the earlier single-line scan missed.

MOCK: uikit.edit is captured; no Telegram.
"""

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import uikit
from leechbot.callbacks import settings as settings_cb
from leechbot.utility.variables import BOT

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / "leechbot/callbacks/settings.py", ROOT / "leechbot/callbacks/dispatcher.py"]
PLAIN_SCREEN = re.compile(r"edit_text\(\s*f?[\"']<b>", re.M)


def test_no_plain_bold_screens_remain_in_owner_settings():
    offenders = [f.name for f in FILES if PLAIN_SCREEN.search(f.read_text(encoding="utf8"))]
    assert offenders == []


class _Query:
    def __init__(self):
        self.message = SimpleNamespace(id=7, chat=SimpleNamespace(id=1))
        self.answers = []

    async def answer(self, *args, **kwargs):
        self.answers.append(args)


def test_metadata_screen_is_a_card_with_escaped_values_and_buttons(monkeypatch):
    shown = {}

    async def fake_edit(target, html_text, client=None, **kwargs):
        shown["html"] = html_text
        shown["markup"] = kwargs.get("reply_markup")
        return target

    monkeypatch.setattr(uikit, "edit", fake_edit)
    monkeypatch.setattr(BOT.Setting, "metadata_title", "<b>My cut</b>", raising=False)
    monkeypatch.setattr(BOT.Setting, "metadata_author", "Ana", raising=False)
    monkeypatch.setattr(BOT.Setting, "metadata_enabled", True, raising=False)

    asyncio.run(settings_cb._handle_metadata_settings(None, _Query()))

    assert "Metadata Settings" in shown["html"]
    assert "&lt;b&gt;My cut&lt;/b&gt;" in shown["html"]  # escaped, not rendered
    assert "<b>My cut</b>" not in shown["html"]
    assert shown["markup"] is not None  # the controls are still attached
