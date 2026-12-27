# ============================================================================
#  AnimeDL — Dashboard API (v1)
# ============================================================================
#  One aggregated, JSON-only view of the running bot for the web console
#  (public/index.html). Both HTTP servers mount it:
#
#    • main.py health server  → /api/v1/*  (primary port; what Render exposes)
#    • leechbot/web/server.py → /api/v1/*  (WEB_PORT, legacy dashboard)
#
#  Everything here is defensive: a dashboard probe must never 500 because a
#  scraper module, psutil or Mongo is unavailable. Every collector returns a
#  sane default instead of raising.
#
#  Auth: when config.WEB_TOKEN is set, every endpoint except /api/v1/ping
#  requires `Authorization: Bearer <token>` or `?token=<token>`. The console
#  accepts `?token=` once, stores it, and sends the header afterwards.
# ============================================================================

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import platform
import re
import socket
import sys
import threading
import time
from urllib.parse import parse_qs
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

import config
from animedl.core.result_details import merge_result, normalize_result

logger = logging.getLogger(__name__)

# Repository root (this file lives at the repo root). NOTE: config.BASE_DIR is
# the *data* directory (/tmp/animedl, /content/... on Colab) — never use it to
# locate shipped assets like public/ or binary/.
REPO_ROOT = Path(__file__).resolve().parent

# ── module state ────────────────────────────────────────────────────────────
_auth_token: str = config.WEB_TOKEN or ""
_started_monotonic = time.monotonic()
_started_at = datetime.now(timezone.utc)
_activity: deque = deque(maxlen=220)        # newest-first event ring buffer
_source_cache: dict = {"at": 0.0, "items": []}  # legacy probe results
_source_probe_cache: dict = {}                 # latest result for every source id
_inventory_cache: dict = {"at": 0.0, "items": []}
_link_cache: dict = {"items": []}
_source_lock = threading.RLock()
_ANIME_REQUEST_LIMIT = 16 * 1024
_ANIME_SEARCH_DEADLINE = 8.0
_ANIME_DETAILS_TIMEOUT = 18.0
_progress: dict = {}          # live transfer progress pushed by the engines
_log_cache: dict = {"at": 0.0, "path": None, "size": 0, "lines": []}

# Keep the dashboard importable on a partially installed bot.  The feature
# module itself is guarded by the collectors below; a missing optional parser
# must not take down the existing status endpoint.
try:
    from console_features import (
        LinkPreviewError, build_source_inventory, fetch_link_metadata,
        probe_source, source_health_summary,
    )
except Exception as exc:  # pragma: no cover - exercised on minimal installs
    logger.debug("console feature helpers unavailable: %s", exc)
    LinkPreviewError = ValueError
    build_source_inventory = None
    fetch_link_metadata = None
    probe_source = None
    source_health_summary = None


SOURCE_LABELS = {
    "hianime": ("Hianime", "hianime.at"),
    "allanime": ("AllAnime", "api.allanime.day"),
    "gogo": ("GogoAnime", "anitaku"),
    "animepahe": ("AnimePahe", "animepahe"),
    "animegg": ("AnimeGG", "animegg.org"),
    "tokyoinsider": ("TokyoInsider", "tokyoinsider.com"),
    "zangetsu": ("Zangetsu", "zangetsu"),
    "aniworld": ("AniWorld", "aniworld.to"),
    "animeworldind": ("AnimeWorld India", "animeworld"),
    "aniwatch": ("AniWatch", "aniwatchtv"),
    "animetsu": ("Animetsu", "animetsu"),
    "anikoto": ("Anikoto", "anikototv.to"),
    "animesalt": ("AnimeSalt", "animesalt.to"),
    "consumet": ("Consumet API", "self-hosted"),
    "aniwatchapi": ("Aniwatch API", "self-hosted"),
}


# ---------------------------------------------------------------------------
# Activity ring buffer
# ---------------------------------------------------------------------------
_LEVEL_WORDS = {
    "error": ("error", "failed", "failure", "exception", "traceback", "fatal",
              "❌", "⛔", "🛑"),
    "warn": ("warning", "warn", "retry", "timeout", "degraded", "⚠", "🐌", "💽"),
}


def add_activity(text: str, level: str = "info") -> None:
    """Record a console event (newest first). Safe to call from anywhere."""
    try:
        clean = re.sub(r"\x1b\[[0-9;]*m", "", str(text)).strip()
        if not clean:
            return
        # The activity feed is user-visible; the original log record remains
        # untouched for diagnostics.
        try:
            from uikit import neutralize_engines
            clean = neutralize_engines(clean)
        except Exception:
            pass
        _activity.appendleft({
            "text": clean[:400],
            "level": level if level in ("ok", "warn", "bad", "info", "acc") else "info",
            "ts": int(time.time()),
        })
    except Exception:  # pragma: no cover - never break a caller over telemetry
        pass


def set_progress(*, percent=None, speed="", eta="", downloaded="", total="",
                 engine="", name="") -> None:
    """Publish live transfer progress (called from every progress funnel)."""
    try:
        _progress.clear()
        _progress.update(
            at=time.monotonic(), percent=percent, speed=speed, eta=eta,
            downloaded=downloaded, total=total, engine=engine, name=name,
        )
    except Exception:
        pass


def clear_progress() -> None:
    try:
        _progress.clear()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Log → activity bridge
# ---------------------------------------------------------------------------
class ActivityLogHandler(logging.Handler):
    """Mirror WARNING+ log records into the console activity feed.

    This is the cheapest way to make the console genuinely useful: every
    engine in the repo already logs through ``logging``, so one handler keeps
    the feed populated (circuit breakers, retries, watchdog actions …) without
    touching 200 files. Identical messages are throttled to one per 60s and
    noisy access logs are ignored.
    """

    SKIP = ("aiohttp.access", "wzgram", "asyncio", "urllib3", "httpx")

    def __init__(self, level: int = logging.WARNING) -> None:
        super().__init__(level=level)
        self._seen: dict = {}

    def emit(self, record: logging.LogRecord) -> None:  # noqa: D401
        try:
            if any(record.name.startswith(prefix) for prefix in self.SKIP):
                return
            message = record.getMessage()
            if not message:
                return
            low = message.lower()
            if "traceback" in low or "task was destroyed" in low:
                return
            key = message[:120]
            now = time.monotonic()
            if now - self._seen.get(key, 0) < 60:
                return
            self._seen[key] = now
            if len(self._seen) > 400:
                self._seen.clear()
            level = "bad" if record.levelno >= logging.ERROR else "warn"
            add_activity(message, level)
        except Exception:
            pass


def install_log_bridge(root: logging.Logger | None = None) -> None:
    """Attach the activity bridge exactly once to the root logger."""
    root = root or logging.getLogger()
    for handler in root.handlers:
        if isinstance(handler, ActivityLogHandler):
            return
    root.addHandler(ActivityLogHandler())


def classify(text: str) -> str:
    low = (text or "").lower()
    for level, words in _LEVEL_WORDS.items():
        if any(w in low for w in words):
            return "bad" if level == "error" else "warn"
    return "info"


# ---------------------------------------------------------------------------
# Small collectors (each fully guarded)
# ---------------------------------------------------------------------------
def _safe_import(name):
    try:
        return __import__(name, fromlist=["*"])
    except Exception:
        return None


def _leech():
    """The leech engine's mutable state classes, or None when not loaded."""
    try:
        from leechbot.utility import variables as v
        return v
    except Exception:
        return None


def _system() -> dict:
    out = {
        "cpu": 0, "cpu_cores": os.cpu_count() or 0, "load": None,
        "ram_used": 0, "ram_total": 0, "ram_percent": 0,
        "disk_used": 0, "disk_total": 0, "disk_free": 0, "disk_percent": 0,
        "process_rss": 0, "python": platform.python_version(), "pid": os.getpid(),
    }
    try:
        import psutil
        ps = psutil
    except Exception:
        ps = None

    if ps is not None:
        try:
            out["cpu"] = round(ps.cpu_percent(interval=None), 1)
        except Exception:
            pass
        try:
            out["cpu_cores"] = ps.cpu_count(logical=True) or out["cpu_cores"]
        except Exception:
            pass
        try:
            out["load"] = round(os.getloadavg()[0], 2)
        except Exception:
            pass
        try:
            mem = ps.virtual_memory()
            out.update(
                ram_used=mem.used, ram_total=mem.total,
                ram_percent=round(mem.percent, 1),
            )
        except Exception:
            pass
        try:
            disk = ps.disk_usage(str(config.WORK_PATH if Path(str(config.WORK_PATH)).exists() else "/"))
            out.update(
                disk_used=disk.used, disk_total=disk.total,
                disk_free=disk.free, disk_percent=round(disk.percent, 1),
            )
        except Exception:
            pass
        try:
            out["process_rss"] = ps.Process(os.getpid()).memory_info().rss
        except Exception:
            pass
    else:
        # crude fallback: /proc/meminfo + os.statvfs
        try:
            with open("/proc/meminfo") as fh:
                info = {k: int(v.split()[0]) * 1024 for k, v in
                        (line.split(":", 1) for line in fh if ":" in line)}
            total, avail = info.get("MemTotal", 0), info.get("MemAvailable", 0)
            out.update(ram_total=total, ram_used=max(0, total - avail),
                       ram_percent=round(100 * (total - avail) / total, 1) if total else 0)
        except Exception:
            pass
        try:
            st = os.statvfs("/")
            total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
            out.update(disk_total=total, disk_free=free, disk_used=total - free,
                       disk_percent=round(100 * (total - free) / total, 1) if total else 0)
        except Exception:
            pass

    return out


def _task() -> dict:
    """Current transfer, shaped for the console's task panel."""
    task = {
        "active": False, "mode": "leech", "type": "normal", "engine": "idle",
        "name": "", "percent": None, "speed": "", "eta": "", "downloaded": "",
        "total": "", "elapsed_human": "", "files_done": 0, "files_total": 0,
    }
    # Live progress wins — it is pushed by every progress funnel (leech
    # status_bar, yt-dlp hook, anime download monitor) into set_progress().
    live = dict(_progress)
    if live and time.monotonic() - live.get("at", 0) < 25:
        task.update({
            "percent": live.get("percent") if isinstance(live.get("percent"), (int, float)) else None,
            "speed": live.get("speed") or "",
            "eta": live.get("eta") or "",
            "downloaded": live.get("downloaded") or "",
            "total": live.get("total") or "",
            # The detailed engine remains in _progress for diagnostics; the
            # public console state is deliberately technology-neutral.
            "engine": "transfer",
            "name": live.get("name") or "",
            "active": True,
        })

    v = _leech()
    if v is None:
        return task

    try:
        bot, msg, transfer, times = v.BOT, v.Messages, v.Transfer, v.BotTimes
        active = bool(getattr(bot.State, "task_going", False))
        mode = getattr(bot.Mode, "mode", "leech")
        task.update(
            active=active or task["active"],
            mode=mode,
            type=getattr(bot.Mode, "type", "normal"),
            engine="transfer" if active or task["active"] else "idle",
            name=task["name"] or getattr(msg, "download_name", "") or getattr(msg, "src_link", "") or "",
        )
        if active:
            try:
                elapsed = int((datetime.now() - times.start_time).total_seconds())
            except Exception:
                elapsed = 0
            task["elapsed_human"] = _human_duration(elapsed)

            # live progress payloads are pushed into Messages.status_head by the
            # leech engine; when present, surface them as a percent/speed pair.
            if task["percent"] is None:
                task["percent"] = _percent_from(getattr(msg, "status_head", "") or "")
            if not task["downloaded"]:
                task["downloaded"] = _size_human(getattr(transfer, "total_down_size", 0))
            files = getattr(transfer, "sent_file", []) or []
            task["files_done"] = len(files)
    except Exception as exc:  # pragma: no cover
        logger.debug("task collector: %s", exc)
    return task


def _percent_from(text: str):
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", text or "")
    if not m:
        return None
    try:
        return max(0.0, min(100.0, float(m.group(1))))
    except Exception:
        return None


def _size_human(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" or n >= 100 else f"{n:.1f} {unit}"
        n /= 1024
    return "0 B"


def _human_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


def _queue() -> dict:
    out = {"pending": 0, "current": False, "items": []}
    v = _leech()
    if v is None:
        return out
    try:
        out["pending"] = int(getattr(v.Queue, "pending", 0) or 0)
        out["current"] = bool(getattr(v.Queue, "current", False))
        raw = list(getattr(v.Queue, "_queue", []) or [])
        for i, item in enumerate(raw[:40], 1):
            links = item.get("links") or []
            first = str(links[0]) if links else ""
            out["items"].append({
                "index": i,
                "links": len(links),
                "first_link": first[:160],
                "title": item.get("name") or _guess_title(first),
                "mode": item.get("mode", "leech"),
                "added_at": _as_epoch(item.get("added_at")),
            })
    except Exception as exc:  # pragma: no cover
        logger.debug("queue collector: %s", exc)
    return out


def _guess_title(link: str) -> str:
    if not link:
        return ""
    try:
        path = link.split("?")[0].rstrip("/").split("/")[-1]
        return path.replace("_", " ").replace("%20", " ")[:120] or link[:120]
    except Exception:
        return link[:120]


def _as_epoch(value):
    try:
        if isinstance(value, datetime):
            return int(value.timestamp())
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            return int(datetime.fromisoformat(value).timestamp())
    except Exception:
        pass
    return int(time.time())


def _transfer() -> dict:
    out = {"total_down_bytes": 0, "files_sent": 0, "files": []}
    v = _leech()
    if v is None:
        return out
    try:
        t = v.Transfer
        out["total_down_bytes"] = int(getattr(t, "total_down_size", 0) or 0)
        names = list(getattr(t, "sent_file_names", []) or [])[-30:]
        out["files_sent"] = len(getattr(t, "sent_file", []) or names)
        out["files"] = [{"name": str(n)[:180]} for n in names]
    except Exception as exc:  # pragma: no cover
        logger.debug("transfer collector: %s", exc)
    return out


def _stats() -> dict:
    out = {"total_tasks": 0, "failed_tasks": 0, "total_downloaded_bytes": 0,
           "total_uploaded_bytes": 0}
    v = _leech()
    if v is None:
        return out
    try:
        s = v.BotStats
        out.update(
            total_tasks=int(getattr(s, "total_tasks", 0) or 0),
            failed_tasks=int(getattr(s, "failed_tasks", 0) or 0),
            total_downloaded_bytes=int(getattr(s, "total_downloaded", 0) or 0),
            total_uploaded_bytes=int(getattr(s, "total_uploaded", 0) or 0),
        )
    except Exception as exc:  # pragma: no cover
        logger.debug("stats collector: %s", exc)
    return out


def _settings() -> dict:
    out: dict = {}
    v = _leech()
    if v is not None:
        try:
            s = v.BOT.Setting
            out = {
                "stream_upload": getattr(s, "stream_upload", "media"),
                "convert_video": getattr(s, "convert_video", "—"),
                "split_video": getattr(s, "split_video", "—"),
                "caption": getattr(s, "caption", "regular"),
                "video_out": getattr(s, "video_out", getattr(v.BOT.Options, "video_out", "mp4")),
                "file_picture_mode": getattr(s, "file_picture_mode", "Auto"),
                "metadata_enabled": bool(getattr(s, "metadata_enabled", False)),
                "metadata_title": getattr(s, "metadata_title", ""),
                "metadata_author": getattr(s, "metadata_author", ""),
                "metadata_caption": getattr(s, "metadata_caption", ""),
                "prefix": getattr(s, "prefix", ""),
                "suffix": getattr(s, "suffix", ""),
                "thumbnail": bool(getattr(s, "thumbnail", False)),
                "photo_mode": getattr(s, "photo_mode", "group"),
                "auto_delete": bool(getattr(s, "auto_delete", False)),
                "auto_delete_delay": getattr(s, "auto_delete_delay", 30),
                "bandwidth_limit": getattr(v.BOT.Options, "bandwidth_limit", "") or "unlimited",
            }
        except Exception:
            pass
    return out


def _config_health() -> dict:
    """Configuration problems surfaced to the console.

    A mistyped numeric env var (API_ID=abc) used to crash the import outright;
    now config collects them and applies defaults. Surfacing the list here means
    an operator sees "2 settings look wrong" on the dashboard instead of a
    working-looking bot with silently clamped limits.
    """
    try:
        import config
        problems = list(getattr(config, "PROBLEMS", []) or [])
        missing = []
        try:
            missing = list(config.missing_required())
        except Exception:
            missing = []
        return {
            "ok": not problems and not missing,
            "problems": problems[:20],
            "missing": missing,
            "version": getattr(config, "VERSION", "?"),
        }
    except Exception as exc:
        return {"ok": False, "problems": [str(exc)], "missing": [], "version": "?"}


def _telegram() -> dict:
    out = {"connected": False, "username": "", "framework": "Wzgram",
           "framework_version": "?"}
    try:
        from shared import app
        me = getattr(app, "me", None)
        out["connected"] = getattr(app, "is_connected", False)
        out["username"] = getattr(me, "username", "") or ""
        try:
            import shared
            info = shared.framework_info()
            out["framework"] = info["name"]
            out["framework_version"] = info["version"]
            out["sleep_threshold"] = int(getattr(app, "sleep_threshold", 0) or 0)
            out["workers"] = int(getattr(app, "workers", 0) or 0)
        except Exception:
            pass
    except Exception as exc:
        logger.debug("telegram collector: %s", exc)
    return out


def _keepalive_watchdog() -> tuple[dict, dict]:
    try:
        import reliability
        return reliability.keepalive.stats(), reliability.watchdog.stats()
    except Exception:
        return {}, {}


def _engines() -> list:
    engines = []
    try:
        from anime_sources.streamdl import find_binary  # type: ignore
        engines.append({"name": "N_m3u8DL-RE", "ok": bool(find_binary()), "note": "HLS downloader"})
    except Exception:
        binary = REPO_ROOT / "binary" / "N_m3u8DL-RE"
        engines.append({"name": "N_m3u8DL-RE", "ok": binary.exists(), "note": "HLS downloader"})
    try:
        from anime_sources.subtitles import find_ffmpeg  # type: ignore
        engines.append({"name": "ffmpeg", "ok": bool(find_ffmpeg()), "note": "muxing & conversion"})
    except Exception:
        import shutil
        engines.append({"name": "ffmpeg", "ok": shutil.which("ffmpeg") is not None,
                        "note": "muxing & conversion"})
    for name, mod, note in (
        ("yt-dlp", "yt_dlp", "2000+ sites"),
        ("gallery-dl", "gallery_dl", "image galleries"),
        ("aria2", "shutil", "multi-connection"),
        ("pymongo", "pymongo", "database driver"),
    ):
        if mod == "shutil":
            import shutil
            ok = shutil.which("aria2c") is not None
        else:
            ok = _safe_import(mod) is not None
        engines.append({"name": name, "ok": ok, "note": note})
    return engines


def _service_health() -> dict:
    """Aggregate internal readiness without publishing component identities."""
    rows = _engines()
    ready = sum(bool(row.get("ok")) for row in rows)
    return {
        "ready": ready,
        "total": len(rows),
        "ok": bool(rows) and ready == len(rows),
    }


def _current_sources(force: bool = False) -> list[dict]:
    """Return the complete registry plus the latest explicit probe results.

    Inventory construction is cached briefly because importing the scraper
    registry can be comparatively expensive.  Probe results are merged on
    every snapshot so a successful/failed check appears immediately.
    """
    now = time.time()
    with _source_lock:
        if force or not _inventory_cache["items"] or now - _inventory_cache["at"] > 30:
            items = []
            if build_source_inventory is not None:
                try:
                    items = build_source_inventory(SOURCE_LABELS)
                except Exception as exc:
                    logger.debug("source inventory collector: %s", exc)
            if not isinstance(items, list):
                items = []
            if not items:
                # A minimal installation still gets a truthful, unprobed list
                # instead of an empty dashboard or a fabricated healthy one.
                try:
                    from anime_sources.base import SOURCE_CYCLE, SOURCE_NAMES
                    fallback_ids = list(dict.fromkeys([*SOURCE_CYCLE, *SOURCE_NAMES]))
                except Exception:
                    fallback_ids = [key for key in SOURCE_LABELS if key not in {"anikoto", "animesalt"}]
                items = [
                    {"id": key, "key": key,
                     "label": SOURCE_LABELS.get(key, (key, ""))[0],
                     "host": SOURCE_LABELS.get(key, ("", ""))[1],
                     "state": "unknown", "health": "unknown", "adult": False,
                     "enabled": True, "disabled": False, "disabled_reason": "",
                     "engine": "legacy", "probed": False, "ok": False,
                     "reachable": False, "note": "not probed yet", "breaker": False}
                    for key in fallback_ids
                ]
            _inventory_cache.update(at=now, items=items)
        items = [dict(item) for item in _inventory_cache["items"]]
        results = dict(_source_probe_cache)
        # Preserve the old cache as an input for clients which used the
        # original probe route directly.
        for old in _source_cache.get("items", []) or []:
            if isinstance(old, dict) and old.get("id"):
                results.setdefault(old["id"], old)
        for item in items:
            result = results.get(item.get("id"))
            if result:
                # Never let a probe result overwrite registry metadata such as
                # adult permission or the display label.
                for key, value in result.items():
                    if key not in {"id", "key", "label", "name", "host", "base_url", "adult", "engine",
                                   "enabled", "disabled", "disabled_reason"}:
                        item[key] = value
        return items


def _source_summary(items: list[dict]) -> dict:
    if source_health_summary is not None:
        try:
            return source_health_summary(items)
        except Exception:
            pass
    return {
        "total": len(items),
        "good": sum(1 for item in items if item.get("state") == "good"),
        "shaky": sum(1 for item in items if item.get("state") == "shaky"),
        "down": sum(1 for item in items if item.get("state") == "down"),
        "unknown": sum(1 for item in items if item.get("state") == "unknown"),
        "restricted": sum(1 for item in items if item.get("state") == "restricted"),
        "probed": sum(1 for item in items if item.get("probed")),
        "adult": sum(1 for item in items if item.get("adult")),
        "disabled": sum(1 for item in items if item.get("disabled") or item.get("enabled") is False),
        "enabled": sum(1 for item in items if not (item.get("disabled") or item.get("enabled") is False)),
    }


def _catalog(items: list[dict] | None = None) -> dict:
    items = _current_sources() if items is None else items
    summary = _source_summary(items)
    catalog_count = None
    try:
        from animedl.scraper import catalog
        catalog_count = len(catalog.source_rows(include_adult=True))
    except Exception as exc:
        logger.debug("catalog count collector: %s", exc)
    if catalog_count is None:
        catalog_count = sum(1 for item in items if item.get("engine") == "catalog")
    installed = False
    try:
        installed = (
            (REPO_ROOT / "animedl" / "scraper" / "anime_sites.py").is_file()
            or (REPO_ROOT / "animedl" / "scraper" / "sites").is_dir()
        )
    except Exception:
        pass
    return {
        # ``sources`` remains the catalog's numeric field used by the original
        # UI and external consumers.  ``configured``/``total`` describe the
        # larger union shown in the source-health inventory.
        "sources": catalog_count,
        "catalog_sources": catalog_count,
        "total": len(items),
        "configured": len(items),
        "installed": installed,
        "health": summary,
        **summary,
    }


def _link_previews() -> list[dict]:
    with _source_lock:
        return [dict(item) for item in _link_cache.get("items", [])]


def _cache_link_preview(preview: dict) -> None:
    if not isinstance(preview, dict) or not preview.get("url"):
        return
    with _source_lock:
        items = [item for item in _link_cache.get("items", []) if item.get("url") != preview.get("url")]
        items.insert(0, preview)
        _link_cache["items"] = items[:20]


def _remember_probe_results(results: list[dict]) -> None:
    with _source_lock:
        for result in results:
            if isinstance(result, dict) and result.get("id"):
                _source_probe_cache[str(result["id"])] = dict(result)
        _inventory_cache["at"] = 0


def _commands() -> list:
    """Return the same complete command reference used by Telegram /help."""
    from animedl.telegram.command_catalog import COMMAND_GROUPS

    groups = []
    for name, entries in COMMAND_GROUPS:
        items = []
        for command, description in entries:
            item = {"cmd": command, "desc": description}
            if description.startswith(("Admin:", "Owner:")):
                item["admin"] = True
            items.append(item)
        groups.append({"name": name, "items": items})
    return groups


# ---------------------------------------------------------------------------
# Log tail
# ---------------------------------------------------------------------------
_LOG_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T][\d:,.]+\s*[-–]\s*(\S+)\s*[-–]\s*(\w+)", re.I)


def tail_logs(limit: int = 200, *, public: bool = False) -> list:
    """Newest-first tail of the bot log, with level + timestamp parsed out.

    The default keeps raw diagnostics for internal callers.  The HTTP console
    opts into presentation cleanup so a visible Logs view does not expose
    implementation names that are intentionally hidden elsewhere.
    """
    limit = max(1, min(int(limit or 200), 1000))
    path = None
    for candidate in (
        getattr(config, "LOGS_PATH", None) and Path(config.LOGS_PATH) / "leechbot.log",
        REPO_ROOT / "logs" / "leechbot.log",
    ):
        try:
            if candidate and Path(candidate).exists():
                path = Path(candidate)
                break
        except Exception:
            continue
    if not path:
        return []

    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            # read at most the last 512 KB — log tails don't need more
            fh.seek(max(0, size - 512 * 1024))
            chunk = fh.read().decode("utf-8", "replace")
    except Exception as exc:
        logger.debug("log read failed: %s", exc)
        return []

    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    parsed = []
    for raw in lines[-limit:][::-1]:
        clean = re.sub(r"\x1b\[[0-9;]*m", "", raw).strip()
        level, ts, text = "info", "", clean
        m = _LOG_RE.match(clean)
        if m:
            ts = clean[:clean.find(" - ") if " - " in clean else 19]
            lvl = m.group(2).lower()
            level = {"warning": "warning", "warn": "warning"}.get(lvl, lvl)
            if level not in ("info", "warning", "error", "debug", "critical"):
                level = "info"
            text = clean[m.end():].lstrip(" -–")
        if public:
            try:
                from uikit import neutralize_engines
                text = neutralize_engines(text)
            except Exception:
                pass
        parsed.append({"ts": ts, "level": level, "text": text[:600]})
    return parsed


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def _check_auth(request) -> bool:
    if not _auth_token:
        return True
    token = request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    if not token:
        token = request.query.get("token", "").strip()
    return bool(token) and _safe_compare(token, _auth_token)


def _safe_compare(a: str, b: str) -> bool:
    """Compare tokens without leaking whether they match early.

    ``hmac.compare_digest`` handles UTF-8 tokens consistently as well as the
    usual ASCII case; the previous manual byte loop was needlessly fragile.
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _deny():
    return web.json_response({"error": "unauthorized"}, status=401)


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------
def snapshot() -> dict:
    system = _system()
    keepalive, watchdog = _keepalive_watchdog()
    status = "ok"
    if watchdog.get("disk_pressure"):
        status = "degraded"
    if system.get("disk_percent", 0) >= 95:
        status = "degraded"

    sources = _current_sources()
    source_health = _source_summary(sources)
    if source_health.get("down"):
        status = "degraded"

    activity = list(_activity)
    if not activity:
        activity = [{
            "text": "Console started — waiting for the first event.",
            "level": "info", "ts": int(time.time()),
        }]

    return {
        "status": status,
        "version": config.VERSION,
        "uptime_s": int(time.monotonic() - _started_monotonic),
        "started_at": _started_at.strftime("%Y-%m-%d %H:%M UTC"),
        "task": _task(),
        "queue": _queue(),
        "transfer": _transfer(),
        "stats": _stats(),
        "system": system,
        "settings": _settings(),
        "config": _config_health(),
        "keepalive": keepalive,
        "watchdog": watchdog,
        "telegram": _telegram(),
        "service_health": _service_health(),
        "catalog": _catalog(sources),
        "sources": sources,
        "source_health": source_health,
        "link_previews": _link_previews(),
        "commands": _commands(),
        "activity": activity,
        "session": {
            "host": socket.gethostname(),
            "platform": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "pid": os.getpid(),
            "auth": bool(_auth_token),
            "owner_set": bool(getattr(config, "OWNER_ID", 0)),
            "mongo": bool(getattr(config, "MONGO_URL", "")),
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Anime search/details (shared with the Telegram rich-card flow)
# ---------------------------------------------------------------------------
async def _anime_payload(request) -> dict:
    """Read a small JSON/form/query payload without unbounded request bodies."""
    if request.method == "GET":
        return dict(request.query)
    if getattr(request, "content_length", None) and request.content_length > _ANIME_REQUEST_LIMIT:
        raise ValueError("Anime request is too large")
    # Read through the stream with a hard byte cap.  Calling request.text() or
    # request.post() first would buffer an arbitrarily large chunked body.
    raw = await request.content.read(_ANIME_REQUEST_LIMIT + 1)
    if len(raw) > _ANIME_REQUEST_LIMIT:
        raise ValueError("Anime request is too large")
    if request.content_type == "application/x-www-form-urlencoded":
        values = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
        return {key: items[-1] if items else "" for key, items in values.items()}
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except (TypeError, ValueError) as exc:
        raise ValueError("Send a JSON body") from exc
    if not isinstance(payload, dict):
        raise ValueError("Send a JSON object")
    return payload


def _anime_source_keys(source: str):
    if not source or source.casefold() == "all":
        return None
    from animedl.scraper import catalog

    valid = {str(row.get("key") or "") for row in catalog.source_rows(include_adult=True)}
    if source not in valid:
        raise ValueError("Unknown anime source")
    return [source]


def _public_anime_results(rows) -> list[dict]:
    output = []
    for row in rows or []:
        item = normalize_result(row, include_episodes=False)
        # The console is intentionally a safe, read-only client.  Adult results
        # are filtered even if a provider returns one despite the permission.
        if item.get("adult"):
            continue
        output.append(item)
    return output


async def _fetch_anime_details(row: dict) -> dict:
    from animedl.scraper import catalog

    anime_id = str(row.get("id") or "")
    if not anime_id:
        return {}
    if row.get("catalog"):
        return await catalog.series(anime_id, allow_adult=False) or {}

    provider = str(row.get("provider") or "")
    if not provider and ":" in anime_id:
        provider = anime_id.split(":", 1)[0]
    if provider and ":" in anime_id:
        from anime_sources import list_provider_episodes

        _provider_id, provider_anime_id = anime_id.split(":", 1)
        entries = await asyncio.get_running_loop().run_in_executor(
            None, list_provider_episodes, provider, provider_anime_id
        )
        return {"episodes": entries or [], "title": row.get("title")}

    # Legacy rows may still resolve through the catalog facade.  Failure is
    # handled by the caller, which returns the original search metadata.
    return await catalog.series(anime_id, allow_adult=False) or {}


async def h_anime_search(request):
    if not _check_auth(request):
        return _deny()
    try:
        payload = await _anime_payload(request)
        query = str(payload.get("q") or payload.get("query") or "").strip()
        if not query:
            return web.json_response({"ok": False, "error": "Enter an anime title"}, status=400)
        if len(query) > 120:
            return web.json_response({"ok": False, "error": "Anime title is too long"}, status=400)
        source = str(payload.get("source") or "all").strip()
        keys = _anime_source_keys(source)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        logger.debug("console anime search setup failed: %s", exc)
        return web.json_response({"ok": False, "error": "Anime sources are temporarily unavailable"}, status=502)

    from animedl.scraper import catalog

    try:
        rows = await asyncio.wait_for(
            catalog.search_all(
                query, keys=keys, deadline=_ANIME_SEARCH_DEADLINE,
                allow_adult=False,
            ),
            timeout=20,
        )
    except Exception as exc:
        logger.debug("console anime search failed: %s", exc)
        return web.json_response(
            {"ok": False, "error": "Anime search is temporarily unavailable"}, status=502
        )
    items = _public_anime_results(rows)
    return web.json_response(
        {"ok": True, "query": query, "results": items, "count": len(items)},
        dumps=_json_dumps,
    )


async def h_anime_details(request):
    if not _check_auth(request):
        return _deny()
    try:
        payload = await _anime_payload(request)
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)

    raw = payload.get("result")
    if isinstance(raw, dict):
        row = raw
    else:
        # GET/script callers can send the same fields at the top level.
        row = {
            key: payload[key] for key in (
                "id", "title", "source", "site", "provider", "type", "url",
                "canonical", "cover", "image", "description", "status", "year",
                "rating", "genres", "keywords", "episodes", "episode_count",
                "adult", "catalog",
            ) if key in payload
        }
    row = normalize_result(row)
    if not row.get("id"):
        return web.json_response({"ok": False, "error": "Result id is required"}, status=400)
    from animedl.scraper import catalog

    adult = bool(
        row.get("adult")
        or catalog.is_adult_id(str(row.get("id") or ""))
        or catalog.is_adult_url(str(row.get("url") or ""))
        or catalog.is_adult_url(str(row.get("canonical") or ""))
    )
    provider = str(row.get("provider") or "")
    if not provider and ":" in str(row.get("id") or ""):
        provider = str(row.get("id")).split(":", 1)[0]
    if provider:
        try:
            from anime_sources import get_provider
            adult = adult or bool(getattr(get_provider(provider), "adult", False))
        except Exception:
            # Unknown providers are handled by the normal enrichment fallback.
            pass
    if adult:
        return web.json_response({"ok": False, "error": "18+ result is not available"}, status=403)

    try:
        info = await asyncio.wait_for(
            _fetch_anime_details(row), timeout=_ANIME_DETAILS_TIMEOUT
        )
    except Exception as exc:
        logger.debug("console anime details enrichment failed: %s", exc)
        info = {}
    details = merge_result(row, info)
    if details.get("adult"):
        return web.json_response({"ok": False, "error": "18+ result is not available"}, status=403)
    return web.json_response(
        {"ok": True, "result": details, "details": details}, dumps=_json_dumps
    )


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
async def h_status(request):
    if not _check_auth(request):
        return _deny()
    return web.json_response(snapshot(), dumps=_json_dumps)


async def h_ping(request):
    return web.json_response({"status": "ok", "bot": "AnimeDL", "version": config.VERSION})


async def h_legacy_queue(request):
    """Compatibility alias for the original dashboard queue endpoint."""
    if not _check_auth(request):
        return _deny()
    return web.json_response(snapshot()["queue"], dumps=_json_dumps)


async def h_legacy_stats(request):
    """Compatibility alias returning the original stats/system payload."""
    if not _check_auth(request):
        return _deny()
    state = snapshot()
    return web.json_response(
        {"stats": state["stats"], "system": state["system"]}, dumps=_json_dumps
    )


async def h_legacy_settings(request):
    """Compatibility alias using the same sanitized settings as v1."""
    if not _check_auth(request):
        return _deny()
    return web.json_response(snapshot()["settings"], dumps=_json_dumps)


async def h_logs(request):
    if not _check_auth(request):
        return _deny()
    try:
        n = int(request.query.get("n", 200))
    except Exception:
        n = 200
    return web.json_response({"lines": tail_logs(n, public=True)}, dumps=_json_dumps)


async def h_cancel(request):
    if not _check_auth(request):
        return _deny()
    try:
        from leechbot.utility.handler import cancelTask
        from leechbot.utility.variables import BOT
        if not BOT.State.task_going:
            return web.json_response({"ok": False, "message": "No active task"})
        await cancelTask("Cancelled from the web console")
        add_activity("Transfer cancelled from the console", "warn")
        return web.json_response({"ok": True, "message": "Task cancelled"})
    except Exception as exc:
        logger.warning("console cancel failed: %s", exc)
        return web.json_response(
            {"ok": False, "message": "Could not cancel the transfer; please try again"},
            status=500,
        )


async def h_clear(request):
    if not _check_auth(request):
        return _deny()
    try:
        from leechbot.utility.variables import Queue
        count = int(getattr(Queue, "pending", 0) or 0)
        Queue.clear()
        add_activity(f"Queue cleared ({count} task(s))", "warn")
        return web.json_response({"ok": True, "message": "Queue cleared"})
    except Exception as exc:
        logger.warning("console clear failed: %s", exc)
        return web.json_response(
            {"ok": False, "message": "Could not clear the queue; please try again"},
            status=500,
        )


def _legacy_probe_entries() -> list[dict]:
    inventory = {item.get("id"): item for item in _current_sources()}
    try:
        from anime_sources.base import SOURCE_CYCLE, SOURCE_NAMES
        # Keep SOURCE_NAMES' original order for legacy API consumers, then
        # append any cycle entry that an older registry may have omitted.
        order = list(SOURCE_NAMES) + [key for key in SOURCE_CYCLE if key not in SOURCE_NAMES]
    except Exception:
        order = list(SOURCE_LABELS)
    entries = []
    for source_id in order:
        entry = dict(inventory.get(source_id) or {
            "id": source_id, "label": SOURCE_LABELS.get(source_id, (source_id, ""))[0],
            "host": SOURCE_LABELS.get(source_id, ("", ""))[1], "engine": "legacy",
        })
        entries.append(entry)
    return entries


def probe_sources_blocking() -> list:
    """Probe the original provider cycle with a cheap search. Blocking.

    This function intentionally remains available with its original route and
    return shape.  The dashboard's all-source mode uses the parallel collector
    below instead.
    """
    if probe_source is None:
        return [{"id": item.get("id"), "ok": False, "reachable": False,
                 "note": "source probe helper unavailable", "breaker": False}
                for item in _legacy_probe_entries()]
    results = []
    for entry in _legacy_probe_entries():
        try:
            result = probe_source(entry, "naruto", timeout=5.0, allow_adult=False)
        except Exception as exc:
            logger.debug("legacy source probe failed for %s: %s", entry.get("id"), exc)
            result = {"id": entry.get("id"), "ok": False, "reachable": False,
                      "probed": True, "probe": "error", "note": "probe failed",
                      "latency_ms": None, "breaker": False}
        # Keep the original fields at the top level for old dashboard clients.
        result.setdefault("label", entry.get("label") or entry.get("id"))
        result.setdefault("host", entry.get("host") or "")
        results.append(result)
    return results


def probe_all_sources_blocking() -> list:
    """Probe every non-restricted registry entry with bounded concurrency."""
    entries = _current_sources(force=True)
    if probe_source is None:
        return entries
    # Adult sources remain visible in the response but are never crawled by
    # this endpoint.  They stay explicitly restricted unless a trusted caller
    # separately supplies the existing global adult permission.
    workers = min(12, max(1, len(entries)))
    import concurrent.futures
    results: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(probe_source, entry, "naruto", 4.0, False): entry
            for entry in entries
        }
        for future in concurrent.futures.as_completed(futures):
            entry = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                logger.debug("source probe failed for %s: %s", entry.get("id"), exc)
                result = {"id": entry.get("id"), "ok": False, "reachable": False,
                          "probed": True, "probe": "error", "note": "probe failed",
                          "latency_ms": None, "breaker": False}
            result.setdefault("label", entry.get("label") or entry.get("id"))
            result.setdefault("host", entry.get("host") or "")
            merged = dict(entry)
            merged.update(result)
            # Probe results must not erase registry/permission metadata.
            for field in ("id", "key", "label", "name", "host", "base_url", "adult", "engine", "priority"):
                merged[field] = entry.get(field, merged.get(field))
            results.append(merged)
    by_id = {result.get("id"): result for result in results}
    # Preserve registry order in the API even though probes finish out of order.
    return [by_id.get(item.get("id"), item) for item in entries]


async def h_probe(request):
    if not _check_auth(request):
        return _deny()
    import asyncio

    all_sources = request.query.get("scope", "").lower() in {"all", "full"} \
        or request.query.get("all", "").lower() in {"1", "true", "yes"}
    source_id = request.query.get("source", "").strip()
    # JSON is optional; query parameters keep the old route easy to call from
    # scripts and health checks.  Read JSON even when a client uses chunked
    # transfer encoding, but never allow an unbounded body.
    if request.method == "POST" and request.content_type == "application/json":
        if request.content_length and request.content_length > 16384:
            return web.json_response({"ok": False, "message": "Probe request is too large"}, status=413)
        raw = await request.text()
        if len(raw) > 16384:
            return web.json_response({"ok": False, "message": "Probe request is too large"}, status=413)
        try:
            payload = json.loads(raw or "{}")
            if isinstance(payload, dict):
                all_sources = all_sources or bool(payload.get("all"))
                source_id = source_id or str(payload.get("source") or "").strip()
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "message": "Invalid JSON body"}, status=400)

    loop = asyncio.get_event_loop()
    try:
        if source_id:
            entry = next((item for item in _current_sources() if item.get("id") == source_id), None)
            if entry is None:
                return web.json_response({"ok": False, "message": "Unknown source"}, status=404)
            if probe_source is None:
                raise RuntimeError("source probe helper unavailable")
            result = await asyncio.wait_for(
                loop.run_in_executor(None, probe_source, entry, "naruto", 5.0, False),
                timeout=20,
            )
            result.setdefault("label", entry.get("label") or entry.get("id"))
            result.setdefault("host", entry.get("host") or "")
            items = [result]
        else:
            collector = probe_all_sources_blocking if all_sources else probe_sources_blocking
            items = await asyncio.wait_for(
                loop.run_in_executor(None, collector), timeout=180 if all_sources else 120,
            )
    except Exception as exc:
        logger.debug("console source probe failed: %s", exc, exc_info=True)
        return web.json_response(
            {"ok": False, "message": "Probe failed; please try again"}, status=500,
        )

    _remember_probe_results(items)
    if all_sources or source_id:
        _source_cache.update(at=time.time(), items=[item for item in items if item.get("priority")])
    else:
        _source_cache.update(at=time.time(), items=items)
    up = sum(1 for item in items if item.get("ok"))
    add_activity(f"Source probe: {up}/{len(items)} reachable", "ok" if up else "bad")
    response_items = _current_sources() if all_sources or source_id else items
    return web.json_response({"ok": True, "sources": response_items, "state": snapshot()}, dumps=_json_dumps)


def _warm_sources():
    """Build inventory without claiming that an unprobed source is healthy."""
    try:
        _current_sources(force=True)
    except Exception as exc:
        logger.debug("source warm-up: %s", exc)


async def h_sources(request):
    if not _check_auth(request):
        return _deny()
    items = _current_sources()
    return web.json_response({
        "ok": True, "sources": items, "source_health": _source_summary(items),
        "catalog": _catalog(items),
    }, dumps=_json_dumps)


async def h_source_probe(request):
    if not _check_auth(request):
        return _deny()
    source_id = request.match_info.get("source_id", "")
    entry = next((item for item in _current_sources() if item.get("id") == source_id), None)
    if entry is None:
        return web.json_response({"ok": False, "message": "Unknown source"}, status=404)
    if probe_source is None:
        return web.json_response({"ok": False, "message": "Probe helper unavailable"}, status=503)
    import asyncio
    try:
        result = await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(None, probe_source, entry, "naruto", 5.0, False),
            timeout=20,
        )
    except Exception as exc:
        logger.debug("single source probe failed for %s: %s", source_id, exc, exc_info=True)
        return web.json_response(
            {"ok": False, "message": "Probe failed; please try again"}, status=500,
        )
    result.setdefault("label", entry.get("label") or entry.get("id"))
    result.setdefault("host", entry.get("host") or "")
    _remember_probe_results([result])
    return web.json_response({"ok": True, "source": result, "state": snapshot()}, dumps=_json_dumps)


async def _preview_url(request) -> str:
    if request.method == "GET":
        return request.query.get("url", "").strip()
    if request.content_length and request.content_length > 16384:
        raise LinkPreviewError("Preview request is too large")
    if request.content_type == "application/x-www-form-urlencoded":
        payload = await request.post()
        return str(payload.get("url") or "").strip()
    raw = await request.text()
    if len(raw) > 16384:
        raise LinkPreviewError("Preview request is too large")
    try:
        payload = json.loads(raw or "{}")
    except (TypeError, ValueError) as exc:
        raise LinkPreviewError("Send a JSON body with a url field") from exc
    if not isinstance(payload, dict):
        raise LinkPreviewError("Send a JSON body with a url field")
    return str(payload.get("url") or "").strip()


async def h_link_preview(request):
    if not _check_auth(request):
        return _deny()
    if fetch_link_metadata is None:
        return web.json_response({"ok": False, "error": "Link preview helper unavailable"}, status=503)
    try:
        url = await _preview_url(request)
        if not url:
            raise LinkPreviewError("Enter a URL to preview")
        preview = await asyncio.get_event_loop().run_in_executor(None, fetch_link_metadata, url)
    except LinkPreviewError as exc:
        return web.json_response({"ok": False, "error": str(exc), "message": str(exc)}, status=400)
    except Exception as exc:
        logger.debug("link preview handler: %s", exc)
        return web.json_response({"ok": False, "error": "The link preview could not be read"}, status=502)
    if not isinstance(preview, dict):
        return web.json_response({"ok": False, "error": "Invalid preview response"}, status=502)
    _cache_link_preview(preview)
    return web.json_response({
        "ok": True, "preview": preview, "url": preview.get("url"),
        "metadata": preview.get("metadata") or {},
        "links": preview.get("links") or [], "media": preview.get("media") or [],
    }, dumps=_json_dumps)


async def h_links(request):
    if not _check_auth(request):
        return _deny()
    items = _link_previews()
    return web.json_response({"ok": True, "links": items, "previews": items}, dumps=_json_dumps)


try:
    from anime_sources import SOURCE_NAMES  # noqa: WPS433
except Exception:  # pragma: no cover
    SOURCE_NAMES = list(SOURCE_LABELS)


# ---------------------------------------------------------------------------
# Live stream (WebSocket) — pushes a snapshot every few seconds
# ---------------------------------------------------------------------------
async def h_ws(request):
    """Stream console state to a browser.

    Auth accepts the token as a query param (browsers can't set headers on a
    WebSocket handshake) or the standard Bearer header. Sends ``{"type":
    "state", "data": {...}}`` frames, and answers ``ping`` keepalives.
    """
    if _auth_token:
        token = request.query.get("token", "") or request.headers.get(
            "Authorization", "").replace("Bearer ", "").strip()
        if not _safe_compare(token, _auth_token):
            return web.Response(status=401, text="unauthorized")

    from aiohttp import WSMsgType

    ws = web.WebSocketResponse(heartbeat=25)
    await ws.prepare(request)

    try:
        await ws.send_json({"type": "state", "data": snapshot()}, dumps=_json_dumps)
        while not ws.closed:
            try:
                msg = await ws.receive(timeout=3.0)
            except Exception:
                msg = None
            if msg is not None:
                if msg.type == WSMsgType.TEXT:
                    if msg.data == "ping":
                        await ws.send_str("pong")
                        continue
                    if msg.data == "status":
                        await ws.send_json({"type": "state", "data": snapshot()}, dumps=_json_dumps)
                        continue
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
            await ws.send_json({"type": "state", "data": snapshot()}, dumps=_json_dumps)
    except Exception as exc:  # pragma: no cover — client went away
        logger.debug("ws stream ended: %s", exc)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return ws


# ---------------------------------------------------------------------------
# JSON helper (datetime-safe)
# ---------------------------------------------------------------------------
def _json_dumps(data) -> str:
    import json
    def default(o):
        if isinstance(o, (datetime,)):
            return o.isoformat()
        if isinstance(o, Path):
            return str(o)
        if isinstance(o, set):
            return list(o)
        return str(o)
    return json.dumps(data, default=default, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Mount
# ---------------------------------------------------------------------------
def register_routes(app: web.Application, *, include_console: bool = True,
                    static_dir: str | Path | None = None) -> None:
    """Attach the v1 API (and optionally the console itself) to an app."""
    global _auth_token
    _auth_token = config.WEB_TOKEN or ""

    def add(method, path, handler):
        """Register a route unless an equivalent one already exists.

        Both servers mount this API; the legacy dashboard also declares a
        couple of the same paths. Rather than blow up on aiohttp's duplicate
        route guard, skip what is already there.
        """
        for existing in app.router.routes():
            if existing.method == method and existing.resource is not None \
                    and getattr(existing.resource, "canonical", "") == path:
                return
        app.router.add_route(method, path, handler)

    add("GET", "/api/v1/ping", h_ping)
    add("GET", "/api/v1/status", h_status)
    add("GET", "/api/v1/logs", h_logs)
    add("POST", "/api/v1/cancel", h_cancel)
    add("POST", "/api/v1/queue/clear", h_clear)
    add("POST", "/api/v1/sources/probe", h_probe)
    add("GET", "/api/v1/sources", h_sources)
    add("POST", "/api/v1/sources/{source_id}/probe", h_source_probe)
    add("GET", "/api/v1/links/preview", h_link_preview)
    add("POST", "/api/v1/links/preview", h_link_preview)
    add("GET", "/api/v1/link-preview", h_link_preview)
    add("POST", "/api/v1/link-preview", h_link_preview)
    add("GET", "/api/v1/links", h_links)
    add("GET", "/api/v1/anime/search", h_anime_search)
    add("POST", "/api/v1/anime/search", h_anime_search)
    add("GET", "/api/v1/anime/details", h_anime_details)
    add("POST", "/api/v1/anime/details", h_anime_details)
    add("GET", "/ws", h_ws)

    # Legacy aliases (old dashboard / external scripts).  These live on the
    # primary listener too, so a single-port deployment does not lose the old
    # API surface when the optional standalone server is not started.
    add("GET", "/api/status", h_status)
    add("GET", "/api/health", h_ping)
    add("GET", "/api/queue", h_legacy_queue)
    add("GET", "/api/stats", h_legacy_stats)
    add("GET", "/api/settings", h_legacy_settings)
    add("POST", "/api/cancel", h_cancel)
    add("POST", "/api/queue/clear", h_clear)

    # Telegram Mini App: its own session auth, so it is registered on both servers.
    from animedl.webapp.routes import routes as webapp_routes
    for method, path, handler in webapp_routes():
        add(method, path, handler)

    public = Path(static_dir) if static_dir else REPO_ROOT / "public"
    if include_console and public.is_dir():
        try:
            app.router.add_static("/assets", public, name="console-assets")
        except Exception:  # already mounted by the other server
            pass

        # Bare filenames as well: index.html is reachable at "/" and some
        # reverse proxies strip the prefix, which used to 404 the stylesheet
        # and script and render the console completely unstyled.
        def _asset_handler(path):
            async def _asset(_request):
                return web.FileResponse(path)
            return _asset

        for asset in ("styles.css", "app.js"):
            if (public / asset).is_file():
                add("GET", f"/{asset}", _asset_handler(public / asset))

        async def _console(_request):
            return web.FileResponse(public / "index.html")

        for route in ("/dashboard", "/console", "/"):
            add("GET", route, _console)
            # aiohttp's add_route() does not implicitly add HEAD. Render and
            # uptime probes use HEAD, so mirror the console routes explicitly.
            add("HEAD", route, _console)


def auth_token() -> str:
    return _auth_token
