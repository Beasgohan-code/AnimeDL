"""Anime-core admin commands rewritten as cards (admin_cmds.py).

MOCK: uikit.reply / uikit.edit are recorders; the database is a stub. No
Telegram calls, no MongoDB.
Regressions: Telegram names, chat titles, ban reasons and mapping names went
into HTML unescaped, so a "<" or "&" broke the whole reply.
"""

import asyncio
from types import SimpleNamespace

import pytest

import uikit
from animedl.telegram.plugins import admin_cmds as ac


class _Db:
    def __init__(self, **overrides):
        self.is_admin_ids = set()
        self.admins = []
        self.mappings = []
        self.banned = []
        self.premium = []
        self.ban_ok = True
        self.calls = []
        for k, v in overrides.items():
            setattr(self, k, v)

    async def is_admin(self, uid):
        return uid in self.is_admin_ids

    async def get_all_admins(self):
        return self.admins

    async def add_admin(self, uid, name):
        self.calls.append(("add_admin", uid, name))

    async def remove_admin(self, uid):
        self.calls.append(("remove_admin", uid))

    async def get_all_mappings(self):
        return self.mappings

    async def set_mapped_channel(self, name, chat_id):
        self.calls.append(("set_mapped_channel", name, chat_id))

    async def remove_mapped_channel(self, chat_id):
        self.calls.append(("remove_mapped_channel", chat_id))

    async def get_user_count(self):
        return 42

    async def ban_user(self, uid, reason):
        self.calls.append(("ban_user", uid, reason))
        return self.ban_ok

    async def unban_user(self, uid):
        return True

    async def banned_users(self):
        return self.banned

    async def set_premium(self, uid, days):
        return True

    async def remove_premium(self, uid):
        return True

    async def list_premium(self):
        return self.premium


class _Client:
    def __init__(self, title="Group"):
        self.title = title

    async def get_chat(self, chat_id):
        return SimpleNamespace(title=self.title)


@pytest.fixture
def world(monkeypatch):
    captured = []

    async def fake_reply(message, html_text, client=None, **kwargs):
        captured.append(html_text)
        return SimpleNamespace(id=7, chat=SimpleNamespace(id=1))

    async def fake_edit(target, html_text, client=None, **kwargs):
        captured.append(html_text)
        return target

    monkeypatch.setattr(uikit, "reply", fake_reply)
    monkeypatch.setattr(uikit, "edit", fake_edit)
    return captured


def _db(monkeypatch, **overrides):
    stub = _Db(**overrides)
    monkeypatch.setattr(ac, "db", stub)
    return stub


def _msg(text, user_id=None, first_name="Ann", reply_user=None):
    user_id = ac.OWNER_ID if user_id is None else user_id
    parts = text.split()
    reply = None
    if reply_user is not None:
        reply = SimpleNamespace(from_user=SimpleNamespace(id=reply_user, first_name="Reply"))
    return SimpleNamespace(
        text=text, command=parts, chat=SimpleNamespace(id=1),
        from_user=SimpleNamespace(id=user_id, first_name=first_name),
        reply_to_message=reply,
    )


def _run(handler, message, client=None):
    return asyncio.run(handler(client or _Client(), message))


# --- escaping regressions -------------------------------------------------

def test_add_admin_escapes_the_first_name(world, monkeypatch):
    _db(monkeypatch)
    msg = _msg("/add_admin")
    msg.reply_to_message = SimpleNamespace(
        from_user=SimpleNamespace(id=55, first_name="Ann <b>&"))
    _run(ac.handle_add_admin, msg)
    html = world[-1]
    assert "Admin Added" in html
    assert "Ann &lt;b&gt;&amp;" in html
    assert "Ann <b>" not in html


def test_setmap_escapes_chat_title_and_anime_name(world, monkeypatch):
    db = _db(monkeypatch)
    _run(ac.handle_setmap, _msg("/setmap -100123 Show <x> & y"), client=_Client("News <&>"))
    html = world[-1]
    assert "Mapping Saved" in html
    assert "Show &lt;x&gt; &amp; y" in html
    assert "News &lt;&amp;&gt;" in html
    assert ("set_mapped_channel", "Show <x> & y", -100123) in db.calls


def test_ban_reason_is_escaped(world, monkeypatch):
    _db(monkeypatch)
    _run(ac.handle_ban, _msg("/ban 999 <i>spam</i>"))
    html = world[-1]
    assert "User Banned" in html
    assert "&lt;i&gt;spam&lt;/i&gt;" in html
    assert "<i>spam</i>" not in html


def test_banlist_escapes_reasons(world, monkeypatch):
    _db(monkeypatch, banned=[{"_id": 9, "ban_status": {"ban_reason": "<script>"}}])
    _run(ac.handle_banlist, _msg("/banlist"))
    assert "&lt;script&gt;" in world[-1]
    assert "<script>" not in world[-1]


def test_admins_list_escapes_admin_names(world, monkeypatch):
    _db(monkeypatch, admins=[{"_id": 77, "name": "A & <B>"}])
    _run(ac.handle_admins_list, _msg("/admins", user_id=ac.OWNER_ID))
    html = world[-1]
    assert "A &amp; &lt;B&gt;" in html
    assert "Owner" in html


def test_maplist_escapes_anime_names(world, monkeypatch):
    _db(monkeypatch, mappings=[{"_id": -100, "anime_names": ["X <y>"]}])
    _run(ac.handle_maplist, _msg("/maplist"))
    assert "X &lt;y&gt;" in world[-1]


# --- denial, usage and empty states --------------------------------------

def test_non_admin_is_refused_with_a_card(world, monkeypatch):
    _db(monkeypatch)
    _run(ac.handle_setmap, _msg("/setmap -100 X", user_id=424242))
    assert "Admins Only" in world[-1]


def test_non_owner_cannot_add_admin(world, monkeypatch):
    db = _db(monkeypatch, is_admin_ids={424242})
    _run(ac.handle_add_admin, _msg("/add_admin 5", user_id=424242))
    assert "Owner Only" in world[-1]
    assert not any(c[0] == "add_admin" for c in db.calls)


def test_ban_without_target_shows_usage(world, monkeypatch):
    _db(monkeypatch)
    _run(ac.handle_ban, _msg("/ban"))
    assert "Ban User" in world[-1]
    assert "/ban 123456789 spamming" in world[-1]


def test_cannot_ban_the_owner(world, monkeypatch):
    db = _db(monkeypatch)
    _run(ac.handle_ban, _msg(f"/ban {ac.OWNER_ID}"))
    assert "cannot be banned" in world[-1]
    assert not any(c[0] == "ban_user" for c in db.calls)


def test_failed_ban_save_is_reported(world, monkeypatch):
    _db(monkeypatch, ban_ok=False)
    _run(ac.handle_ban, _msg("/ban 999"))
    assert "could not be saved" in world[-1]


def test_empty_lists_are_cards(world, monkeypatch):
    _db(monkeypatch)
    _run(ac.handle_banlist, _msg("/banlist"))
    _run(ac.handle_premiumlist, _msg("/premiumlist"))
    _run(ac.handle_maplist, _msg("/maplist"))
    assert "No users are banned" in world[-3]
    assert "No users have Premium" in world[-2]
    assert "No mappings yet" in world[-1]


def test_users_count_is_a_card(world, monkeypatch):
    _db(monkeypatch)
    _run(ac.handle_users_count, _msg("/users"))
    assert "Total users" in world[-1] and "42" in world[-1]


def test_handler_registry_keeps_every_command(monkeypatch):
    """Rewriting must not drop a decorator: each command still has a handler."""
    names = {"setmap", "maplist", "unmap", "add_admin", "rm_admin", "admins", "users",
             "stats", "ping", "restart", "broadcast", "ban", "unban", "banlist",
             "addpremium", "delpremium", "premiumlist"}
    import re
    from pathlib import Path
    src = Path(ac.__file__).read_text(encoding="utf-8")
    found = set(re.findall(r'filters\.command\("(\w+)"\)', src))
    assert names <= found


def test_setrestart_bad_time_error_is_escaped(world, monkeypatch):
    """/setrestart echoed the validation error into HTML; a '<' in it broke the reply."""
    import reliability
    from animedl.telegram.plugins import commands

    def bad(raw):
        raise ValueError("bad time <x>")
    monkeypatch.setattr(reliability, "parse_restart_time", bad)

    async def no_op(*a, **k):
        return None
    monkeypatch.setattr(reliability, "set_scheduled_restart", no_op)
    handler = commands.handle_setrestart
    msg = _msg("/setrestart 99:99")
    asyncio.run(handler(_Client(), msg))
    assert "Invalid Time" in world[-1]
    assert "bad time &lt;x&gt;" in world[-1]
    assert "<x>" not in world[-1]
