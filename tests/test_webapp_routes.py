"""Mini App HTTP routes: session exchange, /me, the admin-only users list, the page, the menu button.

MOCK: database calls are stubs; initData is signed here with a test bot token.
No Telegram servers, no MongoDB (the escaping test uses a fake collection).
"""

import asyncio
import hashlib
import hmac
import json
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import config
from animedl.core.database import Database
from animedl.webapp import auth, routes

TOKEN = "123456:TEST-BOT-TOKEN"
OWNER = 900001
ADMIN = 900002
MEMBER = 900003


def _init_data(user_id, token=TOKEN, *, first="Ana"):
    import time
    fields = {"auth_date": str(int(time.time())),
              "user": json.dumps({"id": user_id, "first_name": first, "username": "u"})}
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(config, "BOT_TOKEN", TOKEN)
    monkeypatch.setattr(config, "OWNER_ID", OWNER)
    state = {"banned": set(), "admins": {ADMIN}, "list_calls": [],
             "rows": [{"_id": 1, "first_name": "A", "username": "a", "premium_secret": "x"}]}

    async def is_admin(uid):
        return int(uid) in state["admins"]

    async def is_user_banned(uid):
        return int(uid) in state["banned"]

    async def list_users(page=1, size=20, query=""):
        state["list_calls"].append((page, size, query))
        return state["rows"], len(state["rows"])

    monkeypatch.setattr(routes.db, "is_admin", is_admin)
    monkeypatch.setattr(routes.db, "is_user_banned", is_user_banned)
    monkeypatch.setattr(routes.db, "list_users", list_users)
    return state


def _run(env_state, scenario):
    async def main():
        app = web.Application()
        for method, path, handler in routes.routes():
            app.router.add_route(method, path, handler)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            return await scenario(client, env_state)
        finally:
            await client.close()
    return asyncio.run(main())


async def _session(client, user_id, **kw):
    resp = await client.post("/api/v1/app/session", json={"init_data": _init_data(user_id, **kw)})
    return resp, (await resp.json())


def test_valid_initdata_gets_a_session(env):
    async def scenario(client, _):
        resp, body = await _session(client, MEMBER)
        assert resp.status == 200
        assert body["ok"] is True and body["token"]
        assert body["user"] == {"id": MEMBER, "first_name": "Ana", "username": "u"}
        assert body["is_admin"] is False
        return body["token"]
    _run(env, scenario)


def test_forged_initdata_is_rejected_without_detail(env):
    async def scenario(client, _):
        bad = _init_data(MEMBER, token="999:OTHER")
        resp = await client.post("/api/v1/app/session", json={"init_data": bad})
        body = await resp.json()
        assert resp.status == 401
        assert body == {"ok": False, "error": "invalid_init_data"}
    _run(env, scenario)


def test_banned_user_gets_no_session(env):
    env["banned"].add(MEMBER)

    async def scenario(client, _):
        resp, body = await _session(client, MEMBER)
        assert resp.status == 403 and body["error"] == "banned"
    _run(env, scenario)


def test_me_needs_a_valid_session(env):
    async def scenario(client, _):
        assert (await client.get("/api/v1/app/me")).status == 401
        _, body = await _session(client, MEMBER)
        ok = await client.get("/api/v1/app/me",
                              headers={"Authorization": f"Bearer {body['token']}"})
        assert ok.status == 200
        assert (await ok.json())["user"]["id"] == MEMBER
        # The shared console token is not an app session.
        shared = await client.get("/api/v1/app/me", headers={"Authorization": "Bearer console"})
        assert shared.status == 401
    _run(env, scenario)


def test_users_list_is_admin_only(env):
    async def scenario(client, _):
        _, member = await _session(client, MEMBER)
        resp = await client.get("/api/v1/app/users",
                                headers={"Authorization": f"Bearer {member['token']}"})
        assert resp.status == 403
        assert env["list_calls"] == []
    _run(env, scenario)


def test_owner_and_admin_see_public_fields_only(env):
    async def scenario(client, _):
        for uid in (OWNER, ADMIN):
            _, session = await _session(client, uid)
            assert session["is_admin"] is True
            resp = await client.get("/api/v1/app/users",
                                    headers={"Authorization": f"Bearer {session['token']}"})
            body = await resp.json()
            assert resp.status == 200
            assert body["items"] == [{"id": 1, "first_name": "A", "username": "a"}]
            assert "premium_secret" not in json.dumps(body)
    _run(env, scenario)


def test_users_paging_is_clamped_and_query_passed_on(env):
    async def scenario(client, _):
        _, session = await _session(client, ADMIN)
        headers = {"Authorization": f"Bearer {session['token']}"}
        resp = await client.get("/api/v1/app/users?page=-4&size=999&q=ana", headers=headers)
        body = await resp.json()
        assert body["page"] == 1 and body["size"] == 50
        assert env["list_calls"][-1] == (1, 50, "ana")
        resp = await client.get("/api/v1/app/users?page=abc&size=x", headers=headers)
        assert (await resp.json())["size"] == 20
    _run(env, scenario)


def test_app_page_is_served(env):
    async def scenario(client, _):
        resp = await client.get("/app")
        assert resp.status == 200
        assert "text/html" in resp.headers.get("Content-Type", "")
    _run(env, scenario)


# --- database query: escaping -----------------------------------------------

class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *_):
        return self

    def skip(self, n):
        self._rows = self._rows[n:]
        return self

    def limit(self, n):
        self._rows = self._rows[:n]
        return self

    async def to_list(self, length=None):
        return list(self._rows)


class _FakeUsers:
    def __init__(self):
        self.filters = []

    async def count_documents(self, flt):
        self.filters.append(flt)
        return 0

    def find(self, flt, projection=None):
        self.filters.append(flt)
        return _FakeCursor([{"_id": 1, "first_name": "A"}])


def test_list_users_escapes_the_search_text():
    db = Database.__new__(Database)
    db.user_data = _FakeUsers()
    items, total = asyncio.run(db.list_users(page=1, size=5, query="a.*(b)"))
    flt = db.user_data.filters[-1]
    pattern = flt["$or"][0]["first_name"]["$regex"]
    assert pattern == r"a\.\*\(b\)"          # metacharacters are literal
    assert "_id" not in json.dumps(flt)      # not a number, so no id match
    assert items == [{"_id": 1, "first_name": "A"}] and total == 0


def test_list_users_matches_a_numeric_id_exactly():
    db = Database.__new__(Database)
    db.user_data = _FakeUsers()
    asyncio.run(db.list_users(query="12345"))
    flt = db.user_data.filters[-1]
    assert {"_id": 12345} in flt["$or"]


def test_list_users_without_a_database_returns_nothing():
    db = Database.__new__(Database)
    db.user_data = None
    assert asyncio.run(db.list_users()) == ([], 0)


# --- start menu button ------------------------------------------------------

def test_start_menu_has_mini_app_button_only_with_https(monkeypatch):
    from animedl.telegram import rich_cards
    monkeypatch.setenv("WEB_URL", "https://bot.example")
    markup = rich_cards.start_keyboard(1)
    web_buttons = [b for row in markup.inline_keyboard for b in row
                   if getattr(b, "web_app", None) is not None]
    assert len(web_buttons) == 1
    assert web_buttons[0].web_app.url == "https://bot.example/app"

    monkeypatch.setenv("WEB_URL", "http://insecure.example")
    markup = rich_cards.start_keyboard(1)
    assert not any(getattr(b, "web_app", None) for row in markup.inline_keyboard for b in row)


# --- front-end assets -------------------------------------------------------

def test_vendor_route_serves_only_whitelisted_files(env):
    async def scenario(client, _):
        ok = await client.get("/app/vendor/anime.min.js")
        assert ok.status == 200
        assert (await client.get("/app/vendor/mo.umd.js")).status == 200
        assert (await client.get("/app/vendor/../../config.py")).status == 404
        assert (await client.get("/app/vendor/config.py")).status == 404
    _run(env, scenario)


def test_app_page_loads_telegram_sdk_and_compiled_app_only():
    html = (routes.PAGE).read_text(encoding="utf8")
    assert "telegram-web-app.js" in html
    assert "/app/vendor/anime.min.js" in html and "/app/vendor/mo.umd.js" in html
    assert "/app/static/app.js" in html
    assert "WEB_TOKEN" not in html
    # The session endpoint lives in the compiled TypeScript bundle.
    bundle = (routes.STATIC_DIR / "app.js").read_text(encoding="utf8")
    assert "/api/v1/app/session" in bundle
    assert "WEB_TOKEN" not in bundle


def test_static_route_serves_only_the_compiled_bundle(env):
    async def scenario(client, _):
        assert (await client.get("/app/static/app.js")).status == 200
        assert (await client.get("/app/static/../../config.py")).status == 404
        assert (await client.get("/app/static/app.ts")).status == 404
        assert (await client.get("/app/static/brand.jpg")).status == 200
        assert (await client.get("/app/static/brand.png")).status == 404
    _run(env, scenario)


# --- search -----------------------------------------------------------------
# MOCK: catalog.search_all is replaced by a fixture list; no provider is contacted.

def _stub_catalog(monkeypatch, rows, seen=None):
    from animedl.scraper import catalog

    async def fake_search(query, keys=None, deadline=None, allow_adult=None, **_):
        if seen is not None:
            seen.append({"query": query, "allow_adult": allow_adult})
        return rows
    monkeypatch.setattr(catalog, "search_all", fake_search)


def test_search_needs_a_session(env):
    async def scenario(client, _):
        assert (await client.get("/api/v1/app/search?q=frieren")).status == 401
    _run(env, scenario)


def test_search_rejects_short_and_long_queries(env):
    async def scenario(client, _):
        _, s = await _session(client, MEMBER)
        h = {"Authorization": f"Bearer {s['token']}"}
        assert (await client.get("/api/v1/app/search?q=a", headers=h)).status == 400
        assert (await client.get("/api/v1/app/search?q=" + "x" * 121, headers=h)).status == 400
    _run(env, scenario)


def test_search_drops_adult_and_unsafe_covers(env, monkeypatch):
    rows = [
        {"id": "p:1", "title": "Frieren", "provider": "p", "cover": "https://img.example/a.jpg",
         "secret_internal": "leak-me", "adult": False},
        {"id": "p:2", "title": "Adult thing", "provider": "p", "adult": True},
        {"id": "p:3", "title": "Plain http", "provider": "p", "cover": "http://img.example/b.jpg"},
    ]
    seen = []
    _stub_catalog(monkeypatch, rows, seen)

    async def scenario(client, _):
        _, s = await _session(client, MEMBER)
        resp = await client.get("/api/v1/app/search?q=frieren",
                                headers={"Authorization": f"Bearer {s['token']}"})
        body = await resp.json()
        assert resp.status == 200 and body["ok"] is True
        titles = [r["title"] for r in body["results"]]
        assert titles == ["Frieren", "Plain http"]           # adult row dropped
        assert body["results"][0]["cover"] == "https://img.example/a.jpg"
        assert body["results"][1]["cover"] == ""              # http cover blocked
        assert "leak-me" not in json.dumps(body)              # internal fields stay out
        assert seen == [{"query": "frieren", "allow_adult": False}]
    _run(env, scenario)


def test_search_provider_failure_is_a_clean_502(env, monkeypatch):
    from animedl.scraper import catalog

    async def boom(*_a, **_k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(catalog, "search_all", boom)

    async def scenario(client, _):
        _, s = await _session(client, MEMBER)
        resp = await client.get("/api/v1/app/search?q=frieren",
                                headers={"Authorization": f"Bearer {s['token']}"})
        body = await resp.json()
        assert resp.status == 502 and body == {"ok": False, "error": "search_unavailable"}
    _run(env, scenario)


# --- sources, adult gate, series -------------------------------------------
# MOCK: catalog sources, search and series are stubbed; no provider is contacted.

SOURCES = [
    {"key": "animepahe", "name": "AnimePahe", "adult": False},
    {"key": "hgasm", "name": "Hgasm", "adult": True},
]


def _stub_sources(monkeypatch, adult_setting):
    from animedl.scraper import catalog
    monkeypatch.setattr(catalog, "source_rows", lambda include_adult=True: SOURCES)
    monkeypatch.setattr(routes.db, "get_user_setting", _const_setting(adult_setting))


def _const_setting(value):
    async def get_user_setting(user_id, key, default=None):
        return value if key == "allow_adult" else default
    return get_user_setting


def _auth_header(env_state, user_id=MEMBER):
    # Helper for the new tests: a session token from the real issuer.
    return {"Authorization": "Bearer " + routes.auth.issue_session(user_id, TOKEN)}


def test_sources_hide_adult_when_not_allowed(env, monkeypatch):
    _stub_sources(monkeypatch, False)

    async def scenario(client, _):
        body = await (await client.get("/api/v1/app/sources", headers=_auth_header(env))).json()
        assert body["adult_allowed"] is False
        assert [s["key"] for s in body["sources"]] == ["animepahe"]
    _run(env, scenario)


def test_sources_show_adult_when_allowed(env, monkeypatch):
    _stub_sources(monkeypatch, True)

    async def scenario(client, _):
        body = await (await client.get("/api/v1/app/sources", headers=_auth_header(env))).json()
        assert body["adult_allowed"] is True
        assert [s["key"] for s in body["sources"]] == ["animepahe", "hgasm"]
    _run(env, scenario)


def test_search_passes_adult_flag_and_drops_adult_rows_when_off(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)
    seen = []

    async def fake_search(query, keys=None, deadline=None, allow_adult=None, **_):
        seen.append((keys, allow_adult))
        return [{"id": "p:1", "title": "Ok", "provider": "p"},
                {"id": "h:2", "title": "Adult", "provider": "h", "adult": True}]
    monkeypatch.setattr(catalog, "search_all", fake_search)

    async def scenario(client, _):
        body = await (await client.get("/api/v1/app/search?q=ok", headers=_auth_header(env))).json()
        assert seen == [(None, False)]
        assert [r["title"] for r in body["results"]] == ["Ok"]
    _run(env, scenario)


def test_search_shows_adult_rows_with_flag_when_allowed(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, True)

    async def fake_search(query, keys=None, deadline=None, allow_adult=None, **_):
        return [{"id": "h:2", "title": "Adult", "provider": "h", "adult": True}]
    monkeypatch.setattr(catalog, "search_all", fake_search)

    async def scenario(client, _):
        body = await (await client.get("/api/v1/app/search?q=ad", headers=_auth_header(env))).json()
        assert body["results"][0]["adult"] is True
    _run(env, scenario)


def test_search_rejects_unknown_source(env, monkeypatch):
    _stub_sources(monkeypatch, False)

    async def scenario(client, _):
        resp = await client.get("/api/v1/app/search?q=ok&source=hgasm", headers=_auth_header(env))
        assert resp.status == 400
        assert (await resp.json())["error"] == "unknown_source"
    _run(env, scenario)


def test_series_returns_episodes_without_media_links(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)

    async def fake_series(sid, allow_adult=None):
        return {"id": sid, "title": "Frieren", "cover": "https://img.example/f.jpg", "adult": False,
                "episodes": [{"episode": "1", "title": "The Journey's End", "url": "https://p.example/ep1",
                              "stream": "https://cdn.example/secret.m3u8"},
                             {"num": 2, "url": "https://p.example/ep2"}]}
    monkeypatch.setattr(catalog, "series", fake_series)

    async def scenario(client, _):
        resp = await client.get("/api/v1/app/series?id=animepahe:frieren", headers=_auth_header(env))
        body = await resp.json()
        assert resp.status == 200
        assert body["seasons"] is None
        assert [e["number"] for e in body["episodes"]] == ["1", "2"]
        dumped = json.dumps(body)
        assert "p.example" not in dumped and "secret.m3u8" not in dumped and "cdn.example" not in dumped
    _run(env, scenario)


def test_series_adult_is_hidden_when_not_allowed(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)

    async def fake_series(sid, allow_adult=None):
        return {"id": sid, "title": "X", "adult": True, "episodes": []}
    monkeypatch.setattr(catalog, "series", fake_series)

    async def scenario(client, _):
        resp = await client.get("/api/v1/app/series?id=hgasm:x", headers=_auth_header(env))
        assert resp.status == 404
    _run(env, scenario)


def test_series_rejects_bad_ids_and_needs_session(env, monkeypatch):
    _stub_sources(monkeypatch, False)

    async def scenario(client, _):
        assert (await client.get("/api/v1/app/series?id=x")).status == 401
        assert (await client.get("/api/v1/app/series?id=a%20b", headers=_auth_header(env))).status == 400
        assert (await client.get("/api/v1/app/series", headers=_auth_header(env))).status == 400
    _run(env, scenario)


# --- live search (SSE) and details -------------------------------------------
# MOCK: catalog.search_all is replaced by a scripted fake that calls the callbacks.

def _sse_events(text):
    events = []
    for block in text.split("\n\n"):
        ev, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if ev:
            events.append((ev, data))
    return events


def test_live_search_streams_results_then_done(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)

    async def fake_search(query, keys=None, deadline=None, allow_adult=None,
                          on_found=None, on_source=None, **_):
        on_source("animepahe", "ok", 1, 2)
        await on_found([{"id": "p:1", "title": "Frieren", "provider": "p"},
                        {"id": "h:9", "title": "Adult", "provider": "h", "adult": True}], 2)
        on_source("hgasm", "ok", 2, 2)
        return []
    monkeypatch.setattr(catalog, "search_all", fake_search)

    async def scenario(client, _):
        resp = await client.get("/api/v1/app/search/stream?q=frie", headers=_auth_header(env))
        assert resp.status == 200
        assert resp.headers["Content-Type"].startswith("text/event-stream")
        events = _sse_events(await resp.text())
        names = [e for e, _ in events]
        assert names[0] == "source" and names[-1] == "done"
        results = [d for e, d in events if e == "result"]
        assert [r["title"] for r in results] == ["Frieren"]          # adult dropped (off)
        assert events[-1][1] == {"count": 1}
    _run(env, scenario)


def test_live_search_reports_provider_failure_as_error_event(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)

    async def boom(*_a, **_k):
        raise RuntimeError("down")
    monkeypatch.setattr(catalog, "search_all", boom)

    async def scenario(client, _):
        events = _sse_events(await (await client.get(
            "/api/v1/app/search/stream?q=frie", headers=_auth_header(env))).text())
        assert events == [("error", {"error": "search_unavailable"})]
    _run(env, scenario)


def test_live_search_requires_session_and_valid_query(env, monkeypatch):
    _stub_sources(monkeypatch, False)

    async def scenario(client, _):
        assert (await client.get("/api/v1/app/search/stream?q=frie")).status == 401
        assert (await client.get("/api/v1/app/search/stream?q=a", headers=_auth_header(env))).status == 400
    _run(env, scenario)


def test_series_details_are_returned_and_capped(env, monkeypatch):
    from animedl.scraper import catalog
    _stub_sources(monkeypatch, False)

    async def fake_series(sid, allow_adult=None):
        return {"id": sid, "title": "Frieren", "adult": False,
                "description": "<b>Elf</b> mage " + "x" * 3000,
                "status": "FINISHED", "year": 2023, "averageScore": 92,
                "genres": ["Fantasy", "Drama"], "type": "ANIME",
                "episodes": [{"episode": "1", "url": "https://p.example/ep1"}]}
    monkeypatch.setattr(catalog, "series", fake_series)

    async def scenario(client, _):
        body = await (await client.get("/api/v1/app/series?id=p:frieren",
                                       headers=_auth_header(env))).json()
        det = body["details"]
        assert det["status"] == "FINISHED" and det["year"] == "2023" and det["score"] == "92"
        assert det["genres"] == ["Fantasy", "Drama"]
        assert len(det["description"]) <= 1500
        assert "<b>" not in det["description"]              # tags stripped
        assert "p.example" not in json.dumps(body)          # still no media links
    _run(env, scenario)


def test_plain_text_turns_br_into_newlines_and_drops_tags():
    from animedl.webapp.routes import _plain_text
    assert _plain_text("A<br><br>B <i>C</i> &amp; D") == "A\n\nB C & D"


# --- DM download link ---------------------------------------------------------

def _post_link(client, env, body, user=MEMBER):
    return client.post("/api/v1/app/download-link", json=body, headers=_auth_header(env, user))


def test_download_link_needs_session_and_valid_fields(env, monkeypatch):
    monkeypatch.setattr(config, "BOT_USERNAME", "animedl_bot")

    async def scenario(client, _):
        assert (await client.post("/api/v1/app/download-link", json={"id": "p:1", "index": 0})).status == 401
        assert (await _post_link(client, env, {"id": "p:1", "index": True})).status == 400
        assert (await _post_link(client, env, {"id": "p:1", "index": -1})).status == 400
        assert (await _post_link(client, env, {"id": "a b", "index": 0})).status == 400
        assert (await _post_link(client, env, {"id": "p:1"})).status == 400
    _run(env, scenario)


def test_download_link_returns_a_bot_start_url_for_the_user(env, monkeypatch):
    from animedl.webapp import handoff
    handoff._reset_for_tests()
    monkeypatch.setattr(config, "BOT_USERNAME", "@animedl_bot")

    async def scenario(client, _):
        resp = await _post_link(client, env, {"id": "animepahe:frieren", "index": 2})
        body = await resp.json()
        assert resp.status == 200 and body["ok"] is True
        assert body["url"].startswith("https://t.me/animedl_bot?start=dl_")
        token = body["url"].split("start=dl_", 1)[1]
        assert len(token) <= 64
        # The bot redeems it for the same user only.
        assert handoff.redeem(token, MEMBER) == {"series_id": "animepahe:frieren", "episode_index": 2}
    _run(env, scenario)


def test_download_link_refuses_when_bot_username_is_unset(env, monkeypatch):
    monkeypatch.setattr(config, "BOT_USERNAME", "")

    async def scenario(client, _):
        resp = await _post_link(client, env, {"id": "p:1", "index": 0})
        assert resp.status == 503
        body = await resp.json()
        assert body["error"] == "bot_username_missing"
        assert "hint" not in body  # a regular member gets no server details
    _run(env, scenario)


def test_owner_gets_the_setup_hint_when_bot_username_is_unset(env, monkeypatch):
    monkeypatch.setattr(config, "BOT_USERNAME", "")

    async def scenario(client, _):
        resp = await _post_link(client, env, {"id": "p:1", "index": 0}, user=OWNER)
        body = await resp.json()
        assert resp.status == 503
        assert "BOT_USERNAME" in body["hint"] and "restart" in body["hint"]
    _run(env, scenario)


def test_search_stream_survives_client_gone_before_headers(env, monkeypatch):
    """The app closed the connection before the stream started. The handler must
    end quietly, not raise ClientConnectionResetError out of response.prepare."""
    import asyncio
    from aiohttp import web
    from aiohttp.client_exceptions import ClientConnectionResetError
    from aiohttp.test_utils import make_mocked_request

    _stub_sources(monkeypatch, False)

    async def gone(self, request):
        raise ClientConnectionResetError("Cannot write to closing transport")
    monkeypatch.setattr(web.StreamResponse, "prepare", gone)

    request = make_mocked_request(
        "GET", "/api/v1/app/search/stream?q=frie", headers=_auth_header(env))
    response = asyncio.run(routes.h_search_stream(request))
    assert isinstance(response, web.StreamResponse)
