"""Admin add/remove force-join channel flows reply with escaped cards.

MOCK: database and Telegram chat lookups are stubs; uikit.reply is a recorder.
No network, no MongoDB. Each flow must also clear its admin state.
"""

import asyncio
from types import SimpleNamespace

import pytest
from wzgram.enums import ChatMemberStatus, ChatType

import uikit
from animedl.core.database import db
from animedl.telegram.plugins.callbacks import admin as admin_mod

ADMIN = 999002
CHANNEL = -1001234567890


@pytest.fixture
def flow(monkeypatch):
    state = {"channels": [], "added": [], "removed": [], "replies": [],
             "chat": None, "member": ChatMemberStatus.ADMINISTRATOR}
    admin_mod.admin_states.clear()

    async def show_channels():
        return list(state["channels"])

    async def add_fsub_channel(cid):
        state["added"].append(cid)
        state["channels"].append(cid)

    async def remove_fsub_channel(cid):
        state["removed"].append(cid)
        state["channels"] = [c for c in state["channels"] if c != cid]

    monkeypatch.setattr(db, "show_channels", show_channels)
    monkeypatch.setattr(db, "add_fsub_channel", add_fsub_channel)
    monkeypatch.setattr(db, "remove_fsub_channel", remove_fsub_channel)

    class Client:
        async def get_chat(self, cid):
            if state["chat"] is None:
                raise RuntimeError("unknown chat")
            return state["chat"]

        async def get_chat_member(self, cid, who):
            return SimpleNamespace(status=state["member"])

        async def export_chat_invite_link(self, cid):
            return "https://t.me/+abc"

    async def fake_reply(message, html_text, client=None, **kwargs):
        state["replies"].append(html_text)
        return None

    monkeypatch.setattr(uikit, "reply", fake_reply)
    state["client"] = Client()
    return state


def _send(flow, text, state_name):
    admin_mod.admin_states[ADMIN] = state_name
    message = SimpleNamespace(text=text, from_user=SimpleNamespace(id=ADMIN))
    asyncio.run(admin_mod.handle_admin_states(flow["client"], message))
    return flow["replies"][-1]


def _channel(title):
    return SimpleNamespace(id=CHANNEL, title=title, type=ChatType.CHANNEL, username=None)


def test_add_rejects_a_non_number(flow):
    card = _send(flow, "not-a-number", "addchnl")
    assert "Invalid channel ID" in card
    assert flow["added"] == []
    # Still waiting for a valid ID, so the admin can retry without starting over.
    assert admin_mod.admin_states.get(ADMIN) == "addchnl"


def test_add_success_escapes_title_and_starts_off(flow):
    flow["chat"] = _channel("News <b>&</b>")
    card = _send(flow, str(CHANNEL), "addchnl")
    assert "Force-join channel added" in card
    assert "News &lt;b&gt;&amp;&lt;/b&gt;" in card
    assert "<b>&</b>" not in card
    assert "starts OFF" in card
    assert flow["added"] == [CHANNEL]
    assert ADMIN not in admin_mod.admin_states


def test_add_refuses_when_bot_is_not_admin(flow):
    flow["chat"] = _channel("Quiet")
    flow["member"] = ChatMemberStatus.MEMBER
    card = _send(flow, str(CHANNEL), "addchnl")
    assert "Bot is not an admin" in card
    assert flow["added"] == []


def test_add_reports_an_existing_channel(flow):
    flow["channels"] = [CHANNEL]
    flow["chat"] = _channel("Known <i>")
    card = _send(flow, str(CHANNEL), "addchnl")
    assert "Already in the list" in card
    assert "Known &lt;i&gt;" in card
    assert flow["added"] == []


def test_remove_existing_channel(flow):
    flow["channels"] = [CHANNEL]
    flow["chat"] = _channel("Gone & more")
    card = _send(flow, str(CHANNEL), "delchnl")
    assert "Channel removed" in card
    assert "Gone &amp; more" in card
    assert flow["removed"] == [CHANNEL]


def test_remove_unknown_channel_explains_itself(flow):
    card = _send(flow, str(CHANNEL), "delchnl")
    assert "Not in the list" in card
    assert flow["removed"] == []


def test_remove_all_clears_the_list(flow):
    flow["channels"] = [CHANNEL, CHANNEL - 1]
    card = _send(flow, "all", "delchnl")
    assert "All channels removed" in card
    assert "2 force-join channel(s)" in card
    assert flow["channels"] == []
