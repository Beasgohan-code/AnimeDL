"""Offline regressions for the force-subscription opt-in and error contact."""
from __future__ import annotations

import asyncio
import importlib
import os
from types import SimpleNamespace

os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "d")
os.environ.setdefault("BOT_TOKEN", "1:dummy")
os.environ.setdefault("OWNER_ID", "1")
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")


def run(coro):
    return asyncio.run(coro)


def test_force_sub_configuration_defaults_and_opt_in():
    import config

    original_env = os.environ.copy()
    try:
        os.environ.pop("FSUB_ENABLED", None)
        os.environ.pop("DEVELOPER_CONTACT", None)
        importlib.reload(config)
        assert config.FSUB_ENABLED is False
        assert config.DEVELOPER_CONTACT == "@Godgohan"

        os.environ["FSUB_ENABLED"] = "true"
        os.environ["DEVELOPER_CONTACT"] = "@ExampleSupport"
        importlib.reload(config)
        assert config.FSUB_ENABLED is True
        assert config.DEVELOPER_CONTACT == "@ExampleSupport"
    finally:
        os.environ.clear()
        os.environ.update(original_env)
        importlib.reload(config)


def test_command_gate_bypasses_database_when_disabled(monkeypatch):
    from animedl.telegram import decorators

    monkeypatch.setattr(decorators.config, "FSUB_ENABLED", False)

    async def forbidden_database_read():
        raise AssertionError("disabled force join must not read MongoDB")

    monkeypatch.setattr(decorators.db, "show_channels", forbidden_database_read)
    calls = []

    @decorators.check_fsub
    async def handler(client, message, *args, **kwargs):
        calls.append((client, message, args, kwargs))
        return "handled"

    marker = object()
    assert run(handler(marker, marker, 1, key="value")) == "handled"
    assert calls == [(marker, marker, (1,), {"key": "value"})]


def test_callback_gate_bypasses_database_when_disabled(monkeypatch):
    from animedl.telegram.plugins.callbacks import helpers

    monkeypatch.setattr(helpers.config, "FSUB_ENABLED", False)

    async def forbidden_database_read():
        raise AssertionError("disabled force join must not read MongoDB")

    monkeypatch.setattr(helpers.db, "show_channels", forbidden_database_read)
    assert run(helpers.check_fsub(object(), 123)) is True


def test_enabled_gates_still_check_the_channel_list(monkeypatch):
    from animedl.telegram import decorators
    from animedl.telegram.plugins.callbacks import helpers

    monkeypatch.setattr(decorators.config, "FSUB_ENABLED", True)
    monkeypatch.setattr(helpers.config, "FSUB_ENABLED", True)
    reads = []

    async def no_channels():
        reads.append("read")
        return []

    monkeypatch.setattr(decorators.db, "show_channels", no_channels)
    monkeypatch.setattr(helpers.db, "show_channels", no_channels)
    message = SimpleNamespace(from_user=SimpleNamespace(id=999))

    @decorators.check_fsub
    async def handler(client, message):
        return "handled"

    assert run(handler(object(), message)) == "handled"
    assert run(helpers.check_fsub(object(), 999)) is True
    assert reads == ["read", "read"]


class _TempMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, text):
        self.edits.append(text)


class _PromptMessage:
    def __init__(self):
        self.temp = _TempMessage()
        self.from_user = SimpleNamespace(id=999)
        self.command = []

    async def reply(self, *args, **kwargs):
        return self.temp

    async def reply_chat_action(self, *args, **kwargs):
        return None


def _capture_uikit_edit(monkeypatch):
    """not_joined now edits through uikit.edit; record the HTML it sends."""
    import uikit
    captured = []

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    monkeypatch.setattr(uikit, "edit", fake_edit)
    return captured


class _InvalidChannelClient:
    async def get_chat_member(self, *args, **kwargs):
        raise RuntimeError("not a member")

    async def get_chat(self, *args, **kwargs):
        raise RuntimeError("CHANNEL_INVALID")


def test_not_joined_channel_error_uses_godgohan(monkeypatch):
    from animedl.telegram import decorators

    monkeypatch.setattr(decorators.config, "DEVELOPER_CONTACT", "@Godgohan")

    async def invalid_channel():
        return [-1001234567890]

    monkeypatch.setattr(decorators.db, "show_channels", invalid_channel)
    edits = _capture_uikit_edit(monkeypatch)
    message = _PromptMessage()
    run(decorators.not_joined(_InvalidChannelClient(), message))

    assert len(edits) == 1
    assert "@Godgohan" in edits[0]
    assert "CHANNEL_INVALID" in edits[0]


def test_not_joined_outer_error_uses_godgohan(monkeypatch):
    from animedl.telegram import decorators

    monkeypatch.setattr(decorators.config, "DEVELOPER_CONTACT", "@Godgohan")

    async def broken_channel_list():
        raise RuntimeError("CHANNEL_INVALID")

    monkeypatch.setattr(decorators.db, "show_channels", broken_channel_list)
    edits = _capture_uikit_edit(monkeypatch)
    message = _PromptMessage()
    run(decorators.not_joined(object(), message))

    assert len(edits) == 1
    assert "@Godgohan" in edits[0]
    assert "CHANNEL_INVALID" in edits[0]


def test_not_joined_error_reason_is_escaped(monkeypatch):
    """Regression: an exception with '<' or '&' broke the HTML of the error card."""
    from animedl.telegram import decorators

    monkeypatch.setattr(decorators.config, "DEVELOPER_CONTACT", "@Godgohan")

    async def broken_channel_list():
        raise RuntimeError("bad <b>chat</b> & more")

    monkeypatch.setattr(decorators.db, "show_channels", broken_channel_list)
    edits = _capture_uikit_edit(monkeypatch)
    message = _PromptMessage()
    run(decorators.not_joined(object(), message))

    assert "bad &lt;b&gt;chat&lt;/b&gt; &amp; more" in edits[0]
    assert "<b>chat</b>" not in edits[0]
