"""HTTP routes for the Telegram Mini App.

Routes:
  GET  /app                       the Mini App page (public/app.html)
  GET  /app/vendor/{name}         whitelisted front-end libraries (public/vendor)
  POST /api/v1/app/session        exchange Telegram initData for an app session
  GET  /api/v1/app/me             the signed-in user (needs a session)
  GET  /api/v1/app/users          all-users page data, admins and owner only
  GET  /api/v1/app/search?q=      anime search for the app (session needed, no adult results)

A session is `Authorization: Bearer <token>`; the token is issued by /session
and checked by animedl.webapp.auth. The shared console WEB_TOKEN does not grant
access here.
"""

from pathlib import Path

from aiohttp import web

import config
from animedl.core.database import db
from animedl.webapp import auth

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PAGE = REPO_ROOT / "public" / "app.html"
VENDOR_DIR = REPO_ROOT / "public" / "vendor"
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
_SEARCH_FIELDS = ("id", "title", "source", "type", "cover", "provider")


def _public_result(row: dict) -> dict:
    """Only the fields the app shows; provider internals and adult rows stay out."""
    out = {}
    for field in _SEARCH_FIELDS:
        value = row.get(field)
        out[field] = str(value)[:300] if value is not None else ""
    if out["cover"] and not out["cover"].startswith("https://"):
        out["cover"] = ""  # only https images are loaded by the page
    return out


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

    try:
        rows = await asyncio.wait_for(
            catalog.search_all(query, deadline=_SEARCH_DEADLINE, allow_adult=False),
            timeout=20,
        )
    except Exception:
        return _json({"ok": False, "error": "search_unavailable"}, status=502)

    items = []
    for row in rows or []:
        item = normalize_result(row, include_episodes=False)
        if item.get("adult"):
            continue
        items.append(_public_result(item))
    return _json({"ok": True, "query": query, "count": len(items), "results": items})


def routes():
    """(method, path, handler) for every Mini App route."""
    return [
        ("GET", "/app", h_page),
        ("HEAD", "/app", h_page),
        ("GET", "/app/vendor/{name}", h_vendor),
        ("POST", "/api/v1/app/session", h_session),
        ("GET", "/api/v1/app/me", h_me),
        ("GET", "/api/v1/app/users", h_users),
        ("GET", "/api/v1/app/search", h_search),
    ]
