"""Force-join controls in the admin panel (📡 Force-join hub) and the dashboard.

MOCK: the database, Telegram chat lookups and show_card are stubs. No network,
no MongoDB. Non-admin and admin users are separate ids, and the real admin
filter from callbacks/admin.py decides who may use each callback.
Regression: the per-channel toggle callbacks had no admin check, so any user
could switch force-join on or off by crafting the callback data.
"""

import asyncio
from types import SimpleNamespace

import pytest

from animedl.core.database import db
from animedl.telegram.plugins.callbacks import admin as admin_mod
from animedl.telegram.plugins.callbacks import fsub

NON_ADMIN = 999001
ADMIN = 999002
CHANNEL = -1001234567890


def _cq(data, user_id):
    """A real CallbackQuery (the regex filter only accepts those) that records answers."""
    from wzgram.types import CallbackQuery

    cq = CallbackQuery.__new__(CallbackQuery)
    cq.data = data
    cq.from_user = SimpleNamespace(id=user_id)
    cq.message = SimpleNamespace()
    cq._answers = []

    async def answer(text=None, show_alert=False, **_):
        cq._answers.append((text, show_alert))

    cq.answer = answer
    return cq


def _chat(title="News & <b>Hub</b>", invite=None):
    return SimpleNamespace(id=CHANNEL, title=title, invite_link=invite, type="channel")


@pytest.fixture
def world(monkeypatch):
    """Stub db, chat lookups and rendering; ADMIN is an admin, NON_ADMIN is not."""
    state = {"channels": [CHANNEL], "modes": {CHANNEL: "off"}, "set": [], "cards": []}

    async def is_admin(uid):
        return int(uid) == ADMIN

    async def show_channels():
        return list(state["channels"])

    async def get_channel_mode(cid):
        return state["modes"].get(cid, "off")

    async def set_channel_mode(cid, mode):
        state["set"].append((cid, mode))
        state["modes"][cid] = mode

    async def total_users_count():
        return 3

    monkeypatch.setattr(db, "is_admin", is_admin)
    monkeypatch.setattr(db, "show_channels", show_channels)
    monkeypatch.setattr(db, "get_channel_mode", get_channel_mode)
    monkeypatch.setattr(db, "set_channel_mode", set_channel_mode)
    monkeypatch.setattr(db, "total_users_count", total_users_count)
    monkeypatch.setattr(db, "fsub_data", object(), raising=False)

    class Client:
        async def get_chat(self, cid):
            if state.get("chat_error"):
                raise RuntimeError("no chat")
            return state.get("chat", _chat())

        async def export_chat_invite_link(self, cid):
            if state.get("export_error"):
                raise RuntimeError("no link")
            return "https://t.me/+abc"

    async def fake_show_card(client, target, html_text, markup=None, **_):
        state["cards"].append((html_text, markup))
        return None

    async def fake_edit_admin(client, cq, body, reply_markup=None, title="", **_):
        state["cards"].append((title + "\n" + body, reply_markup))

    monkeypatch.setattr(fsub, "show_card", fake_show_card)
    monkeypatch.setattr(admin_mod, "_edit_admin", fake_edit_admin)
    state["client"] = Client()
    return state


def _admit(handler, data, user_id):
    """Run the handler's real registered filter (regex + admin) against a callback."""
    hd = handler.handlers[0][0] if isinstance(handler.handlers[0], tuple) else handler.handlers[0]
    return asyncio.run(hd.filters(None, _cq(data, user_id)))


# --- security ---------------------------------------------------------------

CALLBACKS = [
    (fsub.cb_fsub_mode, "fsub_mode"),
    (fsub.cb_fsub_back, "fsub_back"),
    (fsub.cb_rfs_channel, f"rfs_ch_{CHANNEL}"),
    (fsub.cb_rfs_toggle, f"rfs_toggle_{CHANNEL}_on"),
]


@pytest.mark.parametrize("handler,data", CALLBACKS)
def test_force_join_callbacks_refuse_non_admins(world, handler, data):
    assert _admit(handler, data, NON_ADMIN) is False
    assert _admit(handler, data, ADMIN) is True


def test_non_admin_cannot_flip_force_join(world):
    # Even if a filter were bypassed, the toggle itself still refuses to act for
    # unknown channels; the admin filter is the gate that matters.
    assert _admit(fsub.cb_rfs_toggle, f"rfs_toggle_{CHANNEL}_on", NON_ADMIN) is False
    assert world["set"] == []


# --- hub --------------------------------------------------------------------

def test_hub_escapes_channel_titles_and_offers_toggles(world):
    html_text, markup = asyncio.run(fsub.fsub_hub(world["client"]))
    assert "News &amp; &lt;b&gt;Hub&lt;/b&gt;" in html_text
    assert "<b>Hub</b>" not in html_text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert f"rfs_toggle_{CHANNEL}_on" in datas
    assert "admin_addchnl_prompt" in datas and "admin_delchnl_prompt" in datas
    assert "admin_listchnl" in datas and "admin_panel" in datas


def test_hub_with_no_channels_explains_how_to_start(world):
    world["channels"] = []
    html_text, markup = asyncio.run(fsub.fsub_hub(world["client"]))
    assert "No force-join channels yet" in html_text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert not any(d.startswith("rfs_toggle_") for d in datas)
    assert "admin_addchnl_prompt" in datas


def test_hub_shows_unavailable_channel_without_crashing(world):
    world["chat_error"] = True
    html_text, _ = asyncio.run(fsub.fsub_hub(world["client"]))
    assert f"Unavailable ({CHANNEL})" in html_text


# --- toggle -----------------------------------------------------------------

def test_toggle_flips_mode_and_rerenders_hub(world):
    cq = _cq(f"rfs_toggle_{CHANNEL}_on", ADMIN)
    asyncio.run(fsub.cb_rfs_toggle(world["client"], cq))
    assert world["set"] == [(CHANNEL, "on")]
    html_text, markup = world["cards"][-1]
    assert "Enforced" in html_text and "1 of 1" in html_text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert f"rfs_toggle_{CHANNEL}_off" in datas


def test_toggle_refuses_a_channel_not_in_the_list(world):
    cq = _cq(f"rfs_toggle_-100999_on", ADMIN)
    asyncio.run(fsub.cb_rfs_toggle(world["client"], cq))
    assert world["set"] == []
    assert cq._answers and cq._answers[-1][1] is True  # shown as an alert


def test_toggle_needs_mongo_when_db_missing(world, monkeypatch):
    monkeypatch.setattr(db, "fsub_data", None, raising=False)
    cq = _cq(f"rfs_toggle_{CHANNEL}_on", ADMIN)
    asyncio.run(fsub.cb_rfs_toggle(world["client"], cq))
    assert world["set"] == []
    assert "MongoDB" in cq._answers[-1][0]


def test_toggle_rejects_malformed_data(world):
    cq = _cq("rfs_toggle_nonsense", ADMIN)
    asyncio.run(fsub.cb_rfs_toggle(world["client"], cq))
    assert world["set"] == []


# --- dashboard and channel list --------------------------------------------

def test_dashboard_keeps_every_callback_and_plain_labels(world, monkeypatch):
    cq = _cq("admin_panel", ADMIN)
    asyncio.run(admin_mod.cb_admin_panel(world["client"], cq))
    _, markup = world["cards"][-1]
    datas = {b.callback_data for row in markup.inline_keyboard for b in row}
    for needed in ["admin_ban_prompt", "admin_unban_prompt", "admin_banned_list",
                   "admin_broadcast", "fsub_mode", "admin_stats", "admin_addchnl_prompt",
                   "admin_delchnl_prompt", "admin_listchnl", "adl_close", "start"]:
        assert needed in datas, needed
    labels = " ".join(b.text for row in markup.inline_keyboard for b in row)
    assert "Force-join" in labels and "Ban user" in labels
    assert "ʙᴀɴ" not in labels


def test_channel_list_keeps_channel_without_invite_link(world):
    world["export_error"] = True
    world["chat"] = _chat("Quiet Channel", invite=None)
    cq = _cq("admin_listchnl", ADMIN)
    asyncio.run(admin_mod.cb_listchnl(world["client"], cq))
    body = world["cards"][-1][0]
    assert "Quiet Channel" in body
    assert "Unavailable" not in body


def test_channel_list_escapes_title_and_link(world):
    world["chat"] = _chat("A <b>&", invite='https://t.me/x?a=1&b="2"')
    cq = _cq("admin_listchnl", ADMIN)
    asyncio.run(admin_mod.cb_listchnl(world["client"], cq))
    body = world["cards"][-1][0]
    assert "A &lt;b&gt;&amp;" in body
    assert "&quot;2&quot;" in body
    assert "<b>&" not in body


def test_hub_warns_when_server_enforcement_is_off(world, monkeypatch):
    monkeypatch.setattr(fsub, "FSUB_ENABLED", False)
    html_text, _ = asyncio.run(fsub.fsub_hub(world["client"]))
    assert "FSUB_ENABLED" in html_text and "restarts" in html_text


def test_hub_no_warning_when_enforcement_is_on(world, monkeypatch):
    monkeypatch.setattr(fsub, "FSUB_ENABLED", True)
    html_text, _ = asyncio.run(fsub.fsub_hub(world["client"]))
    assert "FSUB_ENABLED" not in html_text
