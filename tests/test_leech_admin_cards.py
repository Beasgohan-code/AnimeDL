"""Leech admin commands: /cancel, /cancel_all, /admin, /logs, /cookies, /update.

MOCK: uikit.reply / uikit.edit are recorders; no Telegram calls, no network.
Regression: /logs used to put raw log text into HTML, so "<" or "&" broke it.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import admin


class _Sent:
    def __init__(self, html):
        self.html = html

    async def delete(self):
        return None


@pytest.fixture
def sent(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return _Sent(html_text)

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    async def no_delete(user_msg, bot_msg):
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    monkeypatch.setattr(admin, "message_deleter", no_delete)
    return captured


def _msg(text, owner=True):
    return SimpleNamespace(
        text=text,
        command=text.split(),
        chat=SimpleNamespace(id=OWNER if owner else 999),
        from_user=SimpleNamespace(id=OWNER if owner else 999),
    )


def _run(handler, text, owner=True):
    return asyncio.run(handler(None, _msg(text, owner)))


@pytest.fixture
def idle(monkeypatch):
    """No task running and an empty queue."""
    monkeypatch.setattr(admin.BOT.State, "task_going", False, raising=False)
    monkeypatch.setattr(type(admin.Queue), "pending", property(lambda self: 0))


def test_cancel_with_nothing_running_is_a_card(sent, idle):
    _run(admin.cancel_command, "/cancel")
    assert "Nothing to Cancel" in sent[-1]


def test_cancel_all_with_nothing_running_is_a_card(sent, idle):
    _run(admin.cancel_all_command, "/cancel_all")
    assert "Queue Cleared" in sent[-1]


def test_admin_panel_lists_allowed_users(sent, monkeypatch):
    monkeypatch.setattr(admin.config, "ALLOWED_USERS", [111], raising=False)
    _run(admin.admin_command, "/admin")
    assert "Admin Panel" in sent[-1]
    assert "111" in sent[-1]


def test_admin_add_invalid_id_is_a_card(sent, monkeypatch):
    monkeypatch.setattr(admin.config, "ALLOWED_USERS", [], raising=False)
    _run(admin.admin_command, "/admin add notanumber")
    assert "Invalid User ID" in sent[-1]


def test_admin_list_empty_says_no_users(sent, monkeypatch):
    monkeypatch.setattr(admin.config, "ALLOWED_USERS", [], raising=False)
    _run(admin.admin_command, "/admin list")
    assert "No users are allowed yet" in sent[-1]


def test_logs_escapes_log_lines(sent, tmp_path, monkeypatch):
    log = tmp_path / "leechbot.log"
    log.write_text("ok line\nERROR <script>alert(1)</script> & more\n", encoding="utf-8")
    monkeypatch.setattr(admin, "LOG_FILE", str(log))
    _run(admin.logs_command, "/logs 5")
    html = sent[-1]
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html
    assert "<pre>" in html


def test_logs_missing_file_is_a_card(sent, tmp_path, monkeypatch):
    monkeypatch.setattr(admin, "LOG_FILE", str(tmp_path / "nope.log"))
    _run(admin.logs_command, "/logs")
    assert "File logging may be disabled" in sent[-1]


def test_cookies_status_card_runs(sent, monkeypatch):
    monkeypatch.setattr(admin.config, "YTDL_COOKIES_FILE", "", raising=False)
    _run(admin.cookies_command, "/cookies")
    assert "Video Site Authentication" in sent[-1]
    assert "Automatic authentication" in sent[-1]


def test_setcookies_is_a_card(sent):
    _run(admin.setcookies_command, "/setcookies")
    assert "Upload Cookies File" in sent[-1]
    assert "/clearcookies" in sent[-1]


def test_update_already_current_is_a_card(sent, monkeypatch):
    import leechbot.updater as updater
    monkeypatch.setattr(updater, "check_for_updates",
                        lambda: {"available": False, "local": "abc1234", "remote": "abc1234", "behind": 0})
    monkeypatch.setattr(updater, "get_local_version", lambda: "7.21.0")
    _run(admin.update_command, "/update")
    assert "Already Up To Date" in sent[-1]
    assert "7.21.0" in sent[-1]


def test_update_changelog_is_escaped(sent, monkeypatch):
    import leechbot.updater as updater
    monkeypatch.setattr(updater, "check_for_updates",
                        lambda: {"available": True, "local": "a", "remote": "b", "behind": 1})
    monkeypatch.setattr(updater, "get_local_version", lambda: "7.21.0")
    monkeypatch.setattr(updater, "get_changelog_since", lambda local: "fix <b>x</b> & y")
    _run(admin.update_command, "/update")
    assert any("fix &lt;b&gt;x&lt;/b&gt; &amp; y" in html for html in sent)
    assert not any("fix <b>x</b>" in html for html in sent)
