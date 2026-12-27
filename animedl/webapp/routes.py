"""HTTP routes for the Telegram Mini App.

Routes:
  GET  /app                       the Mini App page (public/app.html)
  GET  /app/vendor/{name}         whitelisted front-end libraries (public/vendor)
  POST /api/v1/app/session        exchange Telegram initData for an app session
  GET  /api/v1/app/me             the signed-in user (needs a session)
  GET  /api/v1/app/users          all-users page data, admins and owner only
  GET  /api/v1/app/search?q=&source=  anime search (session; adult only when the bot's /adult is on)
  GET  /api/v1/app/sources        selectable sources (adult ones only when allowed)
  GET  /api/v1/app/series?id=     title, cover, details and episode list (no media links)
  GET  /api/v1/app/search/stream  live search as server-sent events (result, source, done)
  POST /api/v1/app/download-link  one-time DM link that queues an episode in the bot

A session is `Authorization: Bearer <token>`; the token is issued by /session
and checked by animedl.webapp.auth. The shared console WEB_TOKEN does not grant
access here.
"""

import re
from pathlib import Path

from aiohttp import web

import config
from animedl.core.database import db
from animedl.webapp import auth

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PAGE = REPO_ROOT / "public" / "app.html"
VENDOR_DIR = REPO_ROOT / "public" / "vendor"
STATIC_DIR = REPO_ROOT / "public" / "miniapp"
STATIC_FILES = {"app.js", "brand.jpg"}
# Only these files are served under /app/vendor; anything else is a 404.
VENDOR_FILES = {"anime.min.js", "mo.umd.js"}


def _json(payload, status: int = 200):
    return web.json_response(payload, status=status)


def _public_user(user: dict) -> dict:
    return {
        "id": int(user.get("id")),
        "first_name": str(user.get("first_name") or "")[:64],
        "username": str(user.get("username") or "")[:64],
    }


def _session_user(request) -> int | None:
    header = request.headers.get("Authorization", "")
    token = header[len("Bearer "):].strip() if header.startswith("Bearer ") else ""
    return auth.read_session(token, config.BOT_TOKEN)


async def _is_admin(user_id: int) -> bool:
    owner = int(getattr(config, "OWNER_ID", 0) or 0)
    if owner and user_id == owner:
        return True
    try:
        return bool(await db.is_admin(user_id))
    except Exception:
        return False


async def h_page(request):
    if not PAGE.is_file():
        return _json({"ok": False, "error": "app page missing"}, status=404)
    return web.FileResponse(PAGE)


async def h_vendor(request):
    name = request.match_info.get("name", "")
    if name not in VENDOR_FILES or not (VENDOR_DIR / name).is_file():
        return _json({"ok": False, "error": "not_found"}, status=404)
    return web.FileResponse(VENDOR_DIR / name)


async def h_static(request):
    name = request.match_info.get("name", "")
    if name not in STATIC_FILES or not (STATIC_DIR / name).is_file():
        return _json({"ok": False, "error": "not_found"}, status=404)
    return web.FileResponse(STATIC_DIR / name, headers={"Cache-Control": "no-cache"})


async def h_session(request):
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "invalid_request"}, status=400)
    init_data = str((body or {}).get("init_data") or "")[:4096]
    try:
        user = auth.verify_init_data(init_data, config.BOT_TOKEN)
    except auth.AuthError:
        # Do not say which check failed: that would help someone forging data.
        return _json({"ok": False, "error": "invalid_init_data"}, status=401)

    user_id = int(user["id"])
    try:
        banned = await db.is_user_banned(user_id)
    except Exception:
        banned = False
    if banned:
        return _json({"ok": False, "error": "banned"}, status=403)

    token = auth.issue_session(user_id, config.BOT_TOKEN)
    return _json({
        "ok": True,
        "token": token,
        "user": _public_user(user),
        "is_admin": await _is_admin(user_id),
    })


async def h_me(request):
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    return _json({"ok": True, "user": {"id": user_id}, "is_admin": await _is_admin(user_id)})


async def h_users(request):
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    if not await _is_admin(user_id):
        return _json({"ok": False, "error": "forbidden"}, status=403)

    def _int(name, default, low, high):
        try:
            return max(low, min(int(request.query.get(name, default)), high))
        except (TypeError, ValueError):
            return default

    page = _int("page", 1, 1, 100000)
    size = _int("size", 20, 1, 50)
    query = str(request.query.get("q", ""))[:64]
    try:
        rows, total = await db.list_users(page=page, size=size, query=query)
    except Exception:
        return _json({"ok": False, "error": "users_unavailable"}, status=503)
    return _json({
        "ok": True,
        "page": page,
        "size": size,
        "total": int(total),
        "items": [_public_user({"id": row.get("_id"), **row}) for row in rows],
    })


_SEARCH_DEADLINE = 8.0
_SEARCH_FIELDS = (
    "id", "title", "source", "type", "cover", "provider",
    "year", "rating", "status", "episode_count", "description",
)


async def _adult_allowed() -> bool:
    """The same switch the bot uses for /adult (global; owner-controlled)."""
    import config as cfg
    try:
        return bool(cfg.as_bool(await db.get_user_setting(
            0, "allow_adult", getattr(cfg, "ALLOW_ADULT", False))))
    except Exception:
        return False


def _public_result(row: dict) -> dict:
    """Only the fields the app shows; provider internals stay out."""
    out = {}
    for field in _SEARCH_FIELDS:
        value = row.get(field)
        limit = 1200 if field == "description" else 300
        out[field] = str(value)[:limit] if value is not None else ""
    out["adult"] = bool(row.get("adult"))
    genres = row.get("genres")
    if isinstance(genres, (list, tuple)):
        out["genres"] = [str(item)[:40] for item in genres[:12] if str(item).strip()]
    else:
        out["genres"] = []
    if out["cover"] and not out["cover"].startswith("https://"):
        out["cover"] = ""  # only https images are loaded by the page
    return out


def _source_keys(source: str, adult_ok: bool) -> list[str] | None:
    """None means all sources. A single key must be a real source the user may see."""
    from animedl.scraper import catalog

    if not source or source == "all":
        return None
    rows = catalog.source_rows(include_adult=True)
    allowed = {
        str(r.get("key")) for r in rows
        if (adult_ok or not r.get("adult"))
        and r.get("enabled", not r.get("disabled", False))
    }
    if source not in allowed:
        raise ValueError("unknown_source")
    return [source]


async def h_sources(request):
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    from animedl.scraper import catalog

    adult_ok = await _adult_allowed()
    rows = []
    for r in catalog.source_rows(include_adult=True):
        if r.get("adult") and not adult_ok:
            continue
        enabled = bool(r.get("enabled", not r.get("disabled", False)))
        rows.append({
            "key": str(r.get("key")),
            "name": str(r.get("name") or r.get("key"))[:64],
            "adult": bool(r.get("adult")),
            "enabled": enabled,
            "disabled": not enabled,
            "disabled_reason": str(r.get("disabled_reason") or "")[:160],
            "health": str(r.get("health") or r.get("status") or "unknown")[:20],
            "status": str(r.get("status") or "unknown")[:20],
        })
    return _json({
        "ok": True, "adult_allowed": adult_ok,
        "enabled_count": sum(1 for row in rows if row["enabled"]),
        "disabled_count": sum(1 for row in rows if not row["enabled"]),
        "sources": rows,
    })


async def h_search(request):
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    query = str(request.query.get("q", "")).strip()
    if len(query) < 2:
        return _json({"ok": False, "error": "query_too_short"}, status=400)
    if len(query) > 120:
        return _json({"ok": False, "error": "query_too_long"}, status=400)

    import asyncio
    from animedl.core.result_details import normalize_result
    from animedl.scraper import catalog

    adult_ok = await _adult_allowed()
    try:
        keys = _source_keys(str(request.query.get("source", "all"))[:40], adult_ok)
    except ValueError:
        return _json({"ok": False, "error": "unknown_source"}, status=400)

    try:
        rows = await asyncio.wait_for(
            catalog.search_all(query, keys=keys, deadline=_SEARCH_DEADLINE, allow_adult=adult_ok),
            timeout=20,
        )
    except Exception:
        return _json({"ok": False, "error": "search_unavailable"}, status=502)

    items = []
    for row in rows or []:
        item = normalize_result(row, include_episodes=False)
        if item.get("adult") and not adult_ok:
            continue
        items.append(_public_result(item))
    return _json({"ok": True, "query": query, "adult_allowed": adult_ok,
                  "count": len(items), "results": items})


async def h_search_stream(request):
    """Live search: server-sent events, one `result` per fresh hit, then `done`."""
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    query = str(request.query.get("q", "")).strip()
    if len(query) < 2 or len(query) > 120:
        return _json({"ok": False, "error": "bad_query"}, status=400)

    import asyncio
    import json as _json_mod
    from animedl.core.result_details import normalize_result
    from animedl.scraper import catalog

    adult_ok = await _adult_allowed()
    try:
        keys = _source_keys(str(request.query.get("source", "all"))[:40], adult_ok)
    except ValueError:
        return _json({"ok": False, "error": "unknown_source"}, status=400)

    response = web.StreamResponse(headers={
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })
    try:
        await response.prepare(request)
    except ConnectionError:
        # The app closed the connection before the stream began (aiohttp raises
        # ClientConnectionResetError, a ConnectionError). Nothing to send; end quietly.
        return response
    queue: asyncio.Queue = asyncio.Queue()
    seen: set[str] = set()

    def push(event, payload):
        queue.put_nowait((event, payload))

    async def on_found(fresh_rows, total_rows):
        for row in fresh_rows or []:
            item = normalize_result(row, include_episodes=False)
            if item.get("adult") and not adult_ok:
                continue
            key = item.get("id") or item.get("title")
            if key in seen:
                continue
            seen.add(key)
            push("result", _public_result(item))
        push("progress", {"found": len(seen)})

    def on_source(key, outcome, done, total):
        push("source", {"key": str(key)[:40], "outcome": str(outcome)[:20],
                        "done": int(done or 0), "total": int(total or 0)})

    async def run():
        try:
            await catalog.search_all(query, keys=keys, deadline=_SEARCH_DEADLINE,
                                     allow_adult=adult_ok, on_found=on_found, on_source=on_source)
            push("done", {"count": len(seen)})
        except Exception:
            push("error", {"error": "search_unavailable"})

    task = asyncio.ensure_future(run())
    try:
        while True:
            try:
                event, payload = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                await response.write(b": keep-alive\n\n")
                continue
            await response.write(
                f"event: {event}\ndata: {_json_mod.dumps(payload, ensure_ascii=False)}\n\n".encode("utf8"))
            if event in ("done", "error"):
                break
    except (ConnectionError, asyncio.CancelledError):
        # The app went away mid-stream; stop the search instead of leaving it running.
        pass
    finally:
        task.cancel()
    try:
        await response.write_eof()
    except Exception:
        pass
    return response


_BR_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]{0,200}>")


def _plain_text(value: str) -> str:
    """Provider HTML to plain text: <br> becomes a newline, other tags are dropped."""
    import html as _html

    value = _BR_RE.sub("\n", value)
    value = _TAG_RE.sub("", value)
    return _html.unescape(value).strip()


def _details(info: dict) -> dict:
    """Public details for the title page. Strings are capped; nothing is invented."""
    from animedl.core.result_details import normalize_result

    item = normalize_result(info, include_episodes=False)
    genres = [str(g)[:40] for g in (item.get("genres") or [])][:20]

    def text(name, limit=200):
        value = item.get(name)
        if value in (None, ""):
            return ""
        return _plain_text(str(value))[:limit]

    return {
        "description": text("description", 1500),
        "status": text("status", 60),
        "type": text("type", 40),
        "year": text("year", 10) or text("seasonYear", 10),
        "score": text("averageScore", 10),
        "source": text("source", 60),
        "genres": genres,
    }


async def h_download_link(request):
    """Create a one-time DM link; the bot queues the episode in the chat."""
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    try:
        body = await request.json()
    except Exception:
        return _json({"ok": False, "error": "invalid_request"}, status=400)
    sid = str((body or {}).get("id") or "").strip()
    index = (body or {}).get("index")
    if not sid or len(sid) > 300 or any(c in sid for c in "\n\r\t "):
        return _json({"ok": False, "error": "bad_id"}, status=400)
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= 5000:
        return _json({"ok": False, "error": "bad_index"}, status=400)

    bot = str(getattr(config, "BOT_USERNAME", "") or "").strip().lstrip("@")
    if not bot:
        payload = {"ok": False, "error": "bot_username_missing"}
        # Setup details are for the owner and admins only.
        if await _is_admin(user_id):
            payload["hint"] = ("Set BOT_USERNAME to the bot's username (without @) in the "
                               "server environment, then restart the service. The value "
                               "is read at startup.")
        return _json(payload, status=503)

    from animedl.webapp import handoff
    token = handoff.create(user_id, sid, index)
    return _json({
        "ok": True,
        "url": f"https://t.me/{bot}?start=dl_{token}",
        "expires_in": handoff.TTL_SECONDS,
    })


def _episode_row(row: dict, index: int) -> dict:
    """Title and number only. Media links are never returned to the app."""
    number = ""
    for key in ("episode", "num", "number", "ep_number"):
        if row.get(key) not in (None, ""):
            number = str(row.get(key))[:16]
            break
    title = str(row.get("title") or "")[:200]
    return {"index": index, "number": number or str(index + 1), "title": title}


async def h_series(request):
    user_id = _session_user(request)
    if user_id is None:
        return _json({"ok": False, "error": "unauthorized"}, status=401)
    sid = str(request.query.get("id", "")).strip()
    if not sid or len(sid) > 300 or any(c in sid for c in "\n\r\t "):
        return _json({"ok": False, "error": "bad_id"}, status=400)

    from animedl.scraper import catalog

    adult_ok = await _adult_allowed()
    try:
        info = await catalog.series(sid, allow_adult=adult_ok)
    except Exception:
        return _json({"ok": False, "error": "series_unavailable"}, status=502)
    if not info:
        return _json({"ok": False, "error": "not_found"}, status=404)
    if info.get("adult") and not adult_ok:
        return _json({"ok": False, "error": "not_found"}, status=404)

    episodes = [_episode_row(e, i) for i, e in enumerate(info.get("episodes") or [])][:2000]
    cover = str(info.get("cover") or "")
    details = _details(info)
    return _json({
        "ok": True,
        "title": str(info.get("title") or sid)[:300],
        "cover": cover if cover.startswith("https://") else "",
        "adult": bool(info.get("adult")),
        "details": details,
        "episode_count": len(episodes),
        # Providers do not expose season structure, so none is invented here.
        "seasons": None,
        "episodes": episodes,
    })


def routes():
    """(method, path, handler) for every Mini App route."""
    return [
        ("GET", "/app", h_page),
        ("HEAD", "/app", h_page),
        ("GET", "/app/vendor/{name}", h_vendor),
        ("GET", "/app/static/{name}", h_static),
        ("POST", "/api/v1/app/session", h_session),
        ("GET", "/api/v1/app/me", h_me),
        ("GET", "/api/v1/app/users", h_users),
        ("GET", "/api/v1/app/search", h_search),
        ("GET", "/api/v1/app/sources", h_sources),
        ("GET", "/api/v1/app/series", h_series),
        ("GET", "/api/v1/app/search/stream", h_search_stream),
        ("POST", "/api/v1/app/download-link", h_download_link),
    ]
