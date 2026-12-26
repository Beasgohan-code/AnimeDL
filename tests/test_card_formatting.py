"""Command replies are formatted cards, not bare bold/plain text.

Regression for: most bot replies were a single bold line or a bare string.
The scan is static (no Telegram); notice() is checked directly.
"""

import re
from pathlib import Path

import uikit

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("animedl", "leechbot")
PLAIN_REPLY = re.compile(
    r"\.(?:reply|reply_text|edit|edit_text)\(\s*f?[\"']<(?:b|blockquote)>"
)


def _sources():
    for d in SCAN_DIRS:
        for path in (ROOT / d).rglob("*.py"):
            if "tests" in path.parts:
                continue
            yield path


def test_notice_is_a_formatted_card_and_escapes_text():
    card = uikit.notice("❌ Invalid range", "<script>x</script> & y")
    assert "Invalid range" in card
    assert "<script>" not in card
    assert "&lt;script&gt;" in card and "&amp;" in card


def test_notice_hint_is_its_own_section():
    card = uikit.notice("✅ Watermark set", "", hint="<b>new</b>")
    assert "&lt;b&gt;new&lt;/b&gt;" in card


def test_no_bare_bold_message_replies_remain():
    offenders = []
    for path in _sources():
        for lineno, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
            if PLAIN_REPLY.search(line):
                offenders.append(f"{path.relative_to(ROOT)}:{lineno}")
    assert offenders == [], offenders
