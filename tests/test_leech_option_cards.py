"""Leech option commands (/setname, /zipaswd, /unzipaswd, /alias family).

MOCK: uikit.reply / uikit.edit are replaced by recorders; no Telegram calls.
Checks: user input is escaped, usage text shows, passwords are never echoed.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from leechbot import OWNER
from leechbot.commands import options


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
    monkeypatch.setattr(options, "message_deleter", no_delete)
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


def test_setname_usage_card_escapes_placeholder(sent):
    _run(options.setname_command, "/setname")
    assert "Set Filename" in sent[-1]
    assert "&lt;filename&gt;" in sent[-1]
    assert "<filename>" not in sent[-1]


def test_setname_escapes_user_input(sent):
    _run(options.setname_command, "/setname <b>evil</b>")
    html = sent[-1]
    assert "<b>evil</b>" not in html
    assert "&lt;b&gt;evil&lt;/b&gt;" in html


def test_zipaswd_never_echoes_the_password(sent):
    _run(options.zipaswd_command, "/zipaswd Sup3rSecret")
    assert "Zip Password Saved" in sent[-1]
    assert "Sup3rSecret" not in sent[-1]


def test_unzipaswd_never_echoes_the_password(sent):
    _run(options.unzipaswd_command, "/unzipaswd Sup3rSecret")
    assert "Extract Password Saved" in sent[-1]
    assert "Sup3rSecret" not in sent[-1]


def test_zipaswd_without_value_shows_usage(sent):
    _run(options.zipaswd_command, "/zipaswd")
    assert "Usage" in sent[-1]
    assert "/zipaswd &lt;password&gt;" in sent[-1]


def test_alias_usage_is_a_card(sent):
    _run(options.alias_command, "/alias")
    assert "Command Alias" in sent[-1]
    assert "/alias &lt;name&gt; &lt;target&gt;" in sent[-1]


def test_aliases_empty_state(sent, monkeypatch):
    monkeypatch.setattr(options, "get_aliases", lambda: {})
    _run(options.aliases_command, "/aliases")
    assert "No aliases set yet" in sent[-1]


def test_aliases_list_is_a_card(sent, monkeypatch):
    monkeypatch.setattr(options, "get_aliases", lambda: {"dl": "tupload"})
    _run(options.aliases_command, "/aliases")
    assert "Command Aliases" in sent[-1]
    assert "/dl" in sent[-1] and "/tupload" in sent[-1]


def test_non_owner_gets_no_reply_for_owner_only_commands(sent):
    _run(options.aliases_command, "/aliases", owner=False)
    _run(options.alias_command, "/alias a b", owner=False)
    assert sent == []


def test_unalias_missing_name_is_not_found_card(sent, monkeypatch):
    monkeypatch.setattr(options, "remove_alias", lambda name: False)
    _run(options.unalias_command, "/unalias nope")
    assert "Not Found" in sent[-1]
