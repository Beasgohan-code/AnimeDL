#!/usr/bin/env python3
"""Local preview harness for the AnimeDL console.

Serves public/ with a *demo* /api/v1/status payload so the dashboard can be
developed and screenshotted without Telegram credentials, Mongo, or the
scrapers. Never used in production — main.py + leechbot/web serve the real API.

    python3 scripts/preview_console.py --port 8099
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
START = time.monotonic()

SOURCES = [
    ("hianime", "Hianime", "hianime.at", True, 412),
    ("allanime", "AllAnime", "api.allanime.day", True, 268),
    ("gogo", "GogoAnime", "anitaku", False, 30001),
    ("animepahe", "AnimePahe", "animepahe.si", True, 690),
    ("animegg", "AnimeGG", "animegg.org", True, 517),
    ("tokyoinsider", "TokyoInsider", "tokyoinsider.com", True, 388),
    ("zangetsu", "Zangetsu", "zangetsu.io", True, 604),
    ("aniworld", "AniWorld", "aniworld.to", True, 455),
    ("anikoto", "Anikoto", "anikototv.to", True, 331),
    ("animesalt", "AnimeSalt", "animesalt.to", True, 372),
]

COMMANDS = [
    {"name": "Anime", "items": [
        {"cmd": "/start", "desc": "Open the main menu"},
        {"cmd": "<anime name>", "desc": "Search & download, multi-quality"},
        {"cmd": "/anime <name>", "desc": "AniList info card"},
        {"cmd": "/nextep <name>", "desc": "Next episode countdown (sub/dub)"},
        {"cmd": "/history", "desc": "Continue watching"},
        {"cmd": "/ongoing", "desc": "Today's airing schedule"},
        {"cmd": "/sources", "desc": "Which sources are alive", "admin": True},
        {"cmd": "/manage", "desc": "Anime bot settings", "admin": True},
    ]},
    {"name": "Downloads", "items": [
        {"cmd": "/tupload", "desc": "Upload files to Telegram"},
        {"cmd": "/gdupload", "desc": "Mirror files to Google Drive"},
        {"cmd": "/ytupload", "desc": "Download via yt-dlp"},
        {"cmd": "/glupload", "desc": "Download image galleries via gallery-dl"},
        {"cmd": "/setname <name>", "desc": "Set custom filename"},
        {"cmd": "/format", "desc": "Choose yt-dlp quality"},
    ]},
    {"name": "Anime catalog", "items": [
        {"cmd": "/search <name>", "desc": "Search the unified anime catalog"},
        {"cmd": "/sources", "desc": "Browse anime and adult sources", "admin": True},
        {"cmd": "/adult on", "desc": "Enable adult sources (admin)", "admin": True},
        {"cmd": "/engines", "desc": "Check Aria2c, yt-dlp and FFmpeg"},
    ]},
]

def link_preview(url: str = "https://example.com/anime/frieren") -> dict:
    """A deterministic demo payload for the dependency-free preview harness."""
    return {
        "ok": True,
        "url": url,
        "metadata": {
            "title": "Frieren: Beyond Journey's End — Episode 12",
            "description": "A rich preview card with OpenGraph, JSON-LD, related links and media metadata.",
            "image": "https://images.example/frieren-ep12.jpg",
            "site_name": "AnimeDL Demo",
            "type": "video.episode",
            "url": url,
            "canonical": url,
            "author": "AnimeDL Demo",
            "published": "2026-12-06",
            "modified": "2026-12-06",
            "year": "2026",
            "rating": "8.7",
            "duration": "PT24M",
            "keywords": ["anime", "Frieren", "episode 12"],
            "genres": ["Adventure", "Fantasy"],
        },
        "links": [
            {"text": "Episode 12 · 1080p", "url": "https://example.com/anime/frieren/12/1080p"},
            {"text": "Episode guide", "url": "https://example.com/anime/frieren/episodes"},
        ],
        "media": [
            {"type": "image", "url": "https://images.example/frieren-ep12.jpg"},
            {"type": "video", "url": "https://cdn.example/frieren-12.m3u8"},
        ],
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


DEMO_ANIME = [
    {
        "id": "demo:frieren", "title": "Frieren: Beyond Journey's End",
        "source": "Hianime", "type": "ANIME", "year": "2023", "rating": "9.1",
        "status": "Completed", "episode_count": 28,
        "genres": ["Adventure", "Drama", "Fantasy"],
        "url": "https://example.com/anime/frieren",
        "cover": "https://images.example/frieren.jpg",
        "description": "An elven mage journeys with her companions after the hero's party disbands. A quiet, thoughtful adventure about time, memory and the people we leave behind.",
        "episodes": [
            {"num": str(i), "title": f"Episode {i}", "url": f"https://example.com/anime/frieren/{i}"}
            for i in range(1, 29)
        ],
    },
    {
        "id": "demo:one-piece", "title": "One Piece", "source": "AllAnime",
        "type": "ANIME", "year": "1999", "rating": "8.8", "status": "Ongoing",
        "episode_count": 3, "genres": ["Action", "Adventure"],
        "url": "https://example.com/anime/one-piece",
        "description": "Monkey D. Luffy and his Straw Hat crew sail the Grand Line in search of the legendary One Piece.",
        "episodes": [
            {"num": str(i), "title": f"Adventure {i}", "url": f"https://example.com/anime/one-piece/{i}"}
            for i in range(1, 4)
        ],
    },
    {
        "id": "demo:solitary", "title": "Solitary Griller", "source": "AnimePahe",
        "type": "ANIME", "year": "2024", "rating": "7.9", "status": "Completed",
        "episode_count": 1, "genres": ["Comedy", "Fantasy"],
        "url": "https://example.com/anime/solitary-griller",
        "description": "A shy young man discovers that his cooking can summon a powerful grilled meat spirit.",
        "episodes": [{"num": "1", "title": "The Grilling Begins", "url": "https://example.com/anime/solitary-griller/1"}],
    },
]


ACTIVITY = [
    ("Frieren S01E12 downloaded — 1080p Dual Audio", "ok"),
    ("Uploaded “Frieren - 12.mkv” to Telegram (1.2 GB)", "ok"),
    ("Circuit breaker tripped on gogo — host unreachable, skipping 900s", "warn"),
    ("Queue cleared by owner via /cancel_all", "warn"),
    ("New ongoing episode detected: One Piece E1082", "info"),
    ("Source probe: 9/10 reachable", "ok"),
    ("yt-dlp extraction finished in 14.2s", "info"),
    ("Watchdog: memory at 71% — gc ran, cache trimmed", "warn"),
]


def status() -> dict:
    t = time.monotonic() - START
    wave = (math.sin(t / 7) + 1) / 2
    pct = (t * 3.2) % 100
    cpu = 18 + wave * 26
    ram_pct = 54 + wave * 9
    sources = []
    for sid, label, host, ok, lat in SOURCES:
        sources.append({"id": sid, "label": label, "host": host, "ok": ok,
                        "reachable": ok, "probed": True, "probe": "ok" if ok else "error",
                        "state": "good" if ok else "down", "health": "good" if ok else "down",
                        "adult": False, "engine": "provider", "latency_ms": lat,
                        "note": "12 result(s)" if ok else "unreachable", "breaker": not ok})
    source_health = {
        "total": len(sources), "good": sum(s["state"] == "good" for s in sources),
        "shaky": 0, "down": sum(s["state"] == "down" for s in sources),
        "unknown": 0, "restricted": 0, "probed": len(sources), "adult": 0,
    }
    activity = []
    for i, (text, lvl) in enumerate(ACTIVITY):
        activity.append({"text": text, "level": lvl, "ts": int(time.time()) - i * 47})
    return {
        "status": "degraded" if any(not s["ok"] for s in sources) else "ok",
        "version": "7.21.0",
        "uptime_s": int(t) + 41040,
        "started_at": "2025-12-04 21:14 UTC",
        "task": {
            "active": True, "mode": "leech", "type": "normal", "engine": "aria2 / direct",
            "name": "[S01-E12] Frieren Beyond Journeys End [1080p] [Dual Audio].mkv",
            "percent": pct, "speed": "18.4 MB/s", "eta": "1m 12s",
            "downloaded": "1.09 GB", "total": "1.24 GB", "elapsed_human": "1m 58s",
            "files_done": 3, "files_total": 4,
        },
        "queue": {
            "pending": 3, "current": True,
            "items": [
                {"index": 1, "links": 1, "title": "One Piece - 1082 [1080p].mkv", "first_link": "https://cdn.example/op-1082", "mode": "leech", "added_at": int(time.time()) - 120},
                {"index": 2, "links": 2, "title": "Jujutsu Kaisen S02 batch", "first_link": "https://cdn.example/jjk-batch", "mode": "mirror", "added_at": int(time.time()) - 260},
                {"index": 3, "links": 1, "title": "Dandadan E09 720p", "first_link": "https://cdn.example/ddd-09", "mode": "leech", "added_at": int(time.time()) - 400},
            ],
        },
        "transfer": {
            "total_down_bytes": 8_734_003_200, "files_sent": 12,
            "files": [
                {"name": "Frieren - 11.mkv", "size_human": "1.1 GB", "chat": "DUMP"},
                {"name": "Frieren - 10.mkv", "size_human": "1.0 GB", "chat": "DUMP"},
                {"name": "Dandadan - 08.mkv", "size_human": "780 MB", "chat": "DUMP"},
            ],
        },
        "stats": {"total_tasks": 214, "failed_tasks": 3,
                  "total_downloaded_bytes": 412_316_057_600,
                  "total_uploaded_bytes": 398_908_293_120},
        "system": {"cpu": round(cpu, 1), "cpu_cores": 8, "load": 1.42,
                   "ram_used": int(ram_pct / 100 * 16 * 1024 ** 3), "ram_total": 16 * 1024 ** 3,
                   "ram_percent": round(ram_pct, 1),
                   "disk_used": 212 * 1024 ** 3, "disk_total": 320 * 1024 ** 3,
                   "disk_free": 108 * 1024 ** 3, "disk_percent": 66.2,
                   "process_rss": 486 * 1024 ** 2, "python": "3.11.9", "pid": 4242},
        # DEMO_BAD_CONFIG=1 shows the console's config-warning state
        "config": (
            {"ok": False,
             "problems": [
                 "SET_INTERVAL='oops' is not a whole number \u2014 using default 60",
                 "WATCHDOG_ENABLED='maybe' is not a boolean (use true/false) \u2014 using True",
             ],
             "missing": ["LOG_CHANNEL"],
             "version": "7.21.0"}
            if os.getenv("DEMO_BAD_CONFIG") else
            {"ok": True, "problems": [], "missing": [], "version": "7.21.0"}
        ),
        "settings": {"stream_upload": "media", "convert_video": "Yes", "split_video": "Split",
                     "caption": "Regular", "prefix": "", "suffix": "", "thumbnail": True,
                     "photo_mode": "Group", "auto_delete": True, "auto_delete_delay": 120,
                     "bandwidth_limit": "unlimited"},
        "keepalive": {"enabled": True, "interval": 300,
                      "external_url": "https://animedl.onrender.com/health",
                      "total_pings": 137, "failed_pings": 1, "last_ok_ago_s": 42.6,
                      "last_error": None},
        "watchdog": {"enabled": True, "interval": 60, "checks": 684,
                     "mem_rss_mb": 486, "mem_action": "ok", "disk_free_mb": 110592,
                     "disk_pressure": False, "task_idle_s": 0.0, "stall_actions": 2,
                     "restarts": 0, "heartbeat_age_s": 12.4},
        "telegram": {"connected": True, "username": "AnimeDLBot",
                     "framework": "WZGram", "framework_version": "3.1.8",
                     "workers": 100, "sleep_threshold": 60},
        "engines": [
            {"name": "N_m3u8DL-RE", "ok": True, "note": "HLS downloader"},
            {"name": "ffmpeg", "ok": True, "note": "muxing & conversion"},
            {"name": "yt-dlp", "ok": True, "note": "2000+ sites"},
            {"name": "gallery-dl", "ok": True, "note": "image galleries"},
            {"name": "aria2", "ok": True, "note": "multi-connection"},
            {"name": "pymongo", "ok": True, "note": "database driver"},
        ],
        "catalog": {"sources": len(sources), "installed": True, "health": source_health},
        "sources": sources,
        "source_health": source_health,
        "link_previews": [link_preview()],
        "commands": COMMANDS,
        "activity": activity,
        "session": {"host": "animedl-7d9f", "platform": "Linux 5.15.0", "python": "3.11.9",
                    "pid": 4242, "auth": False, "owner_set": True, "mongo": True},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


LOGS = [
    {"ts": "2025-12-06 21:02:11", "level": "info", "text": "main - 🚀 AnimeDL v6.0.0 fully started"},
    {"ts": "2025-12-06 21:02:12", "level": "info", "text": "reliability - 💓 Keep-alive active — self-ping every 300s"},
    {"ts": "2025-12-06 21:03:40", "level": "warning", "text": "anime_sources.gogo - circuit breaker OPEN — host unreachable, skipping for 900s"},
    {"ts": "2025-12-06 21:04:02", "level": "info", "text": "animedl.download - 📥 Downloading: Frieren [1080p]"},
    {"ts": "2025-12-06 21:05:18", "level": "info", "text": "leechbot.uploader - Uploaded Frieren - 11.mkv (1.1 GB)"},
    {"ts": "2025-12-06 21:06:31", "level": "error", "text": "leechbot.downloader - aria2 exited with code 3, retrying (1/3)"},
    {"ts": "2025-12-06 21:06:58", "level": "info", "text": "leechbot.downloader - retry 1 succeeded"},
]


async def h_status(_request):
    return web.json_response(status())


async def h_logs(_request):
    return web.json_response({"lines": LOGS})


async def h_ping(_request):
    return web.json_response({"status": "ok", "bot": "AnimeDL", "version": "7.21.0"})


async def h_ok(_request):
    return web.json_response({"ok": True, "message": "demo"})


async def h_probe(_request):
    state = status()
    return web.json_response({"ok": True, "sources": state["sources"], "state": state})


async def h_sources(_request):
    state = status()
    return web.json_response({"ok": True, "sources": state["sources"],
                              "source_health": state["source_health"], "catalog": state["catalog"]})


async def h_source_probe(request):
    source_id = request.match_info.get("source_id", "")
    state = status()
    source = next((item for item in state["sources"] if item["id"] == source_id), None)
    if source is None:
        return web.json_response({"ok": False, "message": "Unknown source"}, status=404)
    return web.json_response({"ok": True, "source": source, "state": state})


async def h_links(_request):
    return web.json_response({"ok": True, "links": [link_preview()], "previews": [link_preview()]})


async def h_anime_search(request):
    if request.method == "GET":
        query = request.query.get("q", "")
    else:
        try:
            payload = await request.json()
            query = payload.get("q", "")
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)
    query = str(query or "").strip()
    if not query:
        return web.json_response({"ok": False, "error": "Enter an anime title"}, status=400)
    needle = query.casefold()
    rows = [row for row in DEMO_ANIME if needle in row["title"].casefold()]
    # Match the production search response: details are fetched on selection.
    compact = [{key: value for key, value in row.items() if key != "episodes"} for row in rows]
    return web.json_response({"ok": True, "query": query, "results": compact, "count": len(compact)})


async def h_anime_details(request):
    if request.method == "GET":
        result_id = request.query.get("id", "")
    else:
        try:
            payload = await request.json()
            result_id = (payload.get("result") or {}).get("id", "")
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)
    row = next((item for item in DEMO_ANIME if item["id"] == result_id), None)
    if row is None:
        return web.json_response({"ok": False, "error": "Result not found"}, status=404)
    return web.json_response({"ok": True, "result": row, "details": row})


async def h_link_preview(request):
    if request.method == "GET":
        url = request.query.get("url", "")
    else:
        try:
            payload = await request.json()
            url = payload.get("url", "")
        except Exception:
            return web.json_response({"ok": False, "error": "Invalid JSON"}, status=400)
    if not url or not str(url).startswith(("http://", "https://")):
        return web.json_response({"ok": False, "error": "Enter a public HTTP(S) URL"}, status=400)
    preview = link_preview(str(url))
    return web.json_response({"ok": True, "preview": preview, "url": preview["url"],
                              "metadata": preview["metadata"], "links": preview["links"],
                              "media": preview["media"]})


async def h_index(_request):
    return web.FileResponse(PUBLIC / "index.html")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8099)))
    args = parser.parse_args()

    app = web.Application()
    app.router.add_get("/api/v1/status", h_status)
    app.router.add_get("/api/v1/logs", h_logs)
    app.router.add_get("/api/v1/ping", h_ping)
    app.router.add_post("/api/v1/cancel", h_ok)
    app.router.add_post("/api/v1/queue/clear", h_ok)
    app.router.add_post("/api/v1/sources/probe", h_probe)
    app.router.add_get("/api/v1/sources", h_sources)
    app.router.add_post("/api/v1/sources/{source_id}/probe", h_source_probe)
    app.router.add_get("/api/v1/links/preview", h_link_preview)
    app.router.add_post("/api/v1/links/preview", h_link_preview)
    app.router.add_get("/api/v1/links", h_links)
    app.router.add_get("/api/v1/anime/search", h_anime_search)
    app.router.add_post("/api/v1/anime/search", h_anime_search)
    app.router.add_get("/api/v1/anime/details", h_anime_details)
    app.router.add_post("/api/v1/anime/details", h_anime_details)
    app.router.add_get("/health", h_ping)
    app.router.add_static("/assets", PUBLIC)
    # Bare filenames too, so the console works whether index.html is served
    # from / or opened through a proxy that rewrites the base path.
    app.router.add_get("/styles.css", lambda _r: web.FileResponse(PUBLIC / "styles.css"))
    app.router.add_get("/app.js", lambda _r: web.FileResponse(PUBLIC / "app.js"))
    for route in ("/", "/dashboard", "/console"):
        app.router.add_get(route, h_index)

    print(f"Console preview → http://0.0.0.0:{args.port}/  (demo data)")
    web.run_app(app, host="0.0.0.0", port=args.port, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
