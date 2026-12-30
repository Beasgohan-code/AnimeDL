"""Unified anime search, episode lookup and download facade.

The per-site implementations live in :mod:`anime_sites`.  This module keeps
that catalog separate from Telegram and from the legacy Anikoto/AnimeSalt
scrapers, while giving the bot one consistent result shape.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import json
import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests

from . import site_registry as _site_registry  # loads each individual scraper module
from . import anime_sites
from .upstream_adapter import install_upstream

# Add the newer video adapters after the individual site registry is loaded.
install_upstream()

log = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
ALLANIME_API = "https://api.allanime.day/api"
ALLANIME_WEB_BASE = "https://allanime.day"
ANIMEPAHE_BASE = "https://animepahe.com"
ANIMEPAHE_MIRRORS = (
    ANIMEPAHE_BASE, "https://animepahe.si", "https://animepahe.ru",
)
SEARCH_LANES = 56
SEARCH_TIMEOUT = 4.0
SEARCH_DEADLINE = 11.0
SEARCH_CACHE_TTL = 120.0
SERIES_CACHE_TTL = 600.0
SOURCES_CACHE_TTL = 300.0
_CACHE_MAX = 1024

_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=96, thread_name_prefix="animedl-catalog")


async def _in_pool(func, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_EXECUTOR, functools.partial(func, *args, **kwargs))


_cache_lock = threading.Lock()
_cache: dict[tuple, tuple[float, Any]] = {}


def _cache_get(key: tuple):
    now = time.time()
    with _cache_lock:
        item = _cache.get(key)
        if not item:
            return False, None
        expires, value = item
        if expires < now:
            _cache.pop(key, None)
            return False, None
        return True, value


def _cache_set(key: tuple, value: Any, ttl: float) -> None:
    now = time.time()
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            for stale in [k for k, (exp, _) in _cache.items() if exp < now][:256]:
                _cache.pop(stale, None)
            if len(_cache) >= _CACHE_MAX:
                _cache.clear()
        _cache[key] = (now + ttl, value)


def clear_caches() -> None:
    """Drop every TTL cache (tests, owner diagnostics, manual refresh)."""
    with _cache_lock:
        _cache.clear()


def cache_stats() -> dict[str, int]:
    now = time.time()
    with _cache_lock:
        live = sum(1 for exp, _ in _cache.values() if exp >= now)
        return {"entries": live, "limit": _CACHE_MAX}


class SearchBatch(list):
    """List-compatible search rows with an optional provider error."""

    def __init__(self, values=(), error: str | None = None, errors=()):
        super().__init__(values)
        self.errors = list(errors or ([] if error is None else [error]))
        self.error = error or (self.errors[-1] if self.errors else None)


def _search_error(exc: Exception) -> str:
    """A bounded diagnostic without dumping credentials or full URLs."""
    text = re.sub(r"https?://\S+", "<url>", str(exc) or type(exc).__name__)
    text = " ".join(text.split())
    return f"{type(exc).__name__}: {text}"[:180]


def _provider_source_keys() -> list[str]:
    """Sources whose search/episode/download flow lives in ``anime_sources``.

    The catalog predates those adapters and has a few overlapping, much simpler
    HTML scrapers.  Prefer the maintained provider engine for the overlapping
    keys; the generic catalog remains available for sources it alone supports.
    """
    from anime_sources.base import SOURCE_CYCLE

    keys = [key for key in SOURCE_CYCLE if key not in ("animetsu", "aniwatch")]
    keys += ["consumet", "aniwatchapi"]
    return list(dict.fromkeys(keys))


def _legacy_source_keys() -> list[str]:
    return ["animetsu", "aniwatch"]


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _result(row: dict[str, Any], key: str | None = None) -> dict[str, Any] | None:
    if not isinstance(row, dict) or not row.get("title") or not row.get("id"):
        return None
    sid = str(row["id"])
    prefix = sid.split(":", 1)[0] if ":" in sid else key or "allanime"
    cover = str(
        row.get("cover") or row.get("poster") or row.get("thumbnail")
        or row.get("image") or row.get("cover_url") or row.get("thumb") or ""
    )
    site = anime_sites.SITES.get(prefix)
    result = {
        **row,
        "id": sid,
        "title": _clean(row.get("title"))[:160],
        "url": str(
            row.get("url") or row.get("canonical") or row.get("canonical_url")
            or row.get("link") or row.get("id") or ""
        ),
        "cover": cover,
        "poster": cover,
        "source": _clean(row.get("source") or (site.name if site else "") or key or prefix),
        "site": prefix,
        "adult": bool(row.get("adult") or (site and site.adult)),
        "type": row.get("type") or "ANIME",
        "catalog": True,
    }
    # Keep optional metadata that scrapers already provide, bounded for UI use.
    for field in ("year", "rating", "status", "description", "genres"):
        if row.get(field) not in (None, "", [], {}):
            result[field] = row[field]
    return result


def _allanime_gql(query: str, variables: dict[str, Any]) -> dict | None:
    search_query = """
    query($search: SearchInput, $limit: Int, $page: Int) {
      shows(search: $search, limit: $limit, page: $page) {
        edges { _id name thumbnail availableEpisodes }
      }
    }"""
    show_query = """
    query($showId: String!) {
      show(_id: $showId) { _id name thumbnail availableEpisodesDetail }
    }"""
    episode_query = """
    query($showId: String!, $episodeString: String!) {
      episode(showId: $showId, episodeString: $episodeString) {
        episodeString sourceUrls { sourceName sourceUrl }
      }
    }"""
    statement = {"search": search_query, "show": show_query, "episode": episode_query}[query]
    try:
        response = requests.get(ALLANIME_API, params={"variables": json.dumps(variables), "query": statement},
                                headers={**HEADERS, "Accept": "application/json"}, timeout=18)
        if response.status_code != 200:
            return None
        return response.json()
    except Exception as exc:
        log.debug("AllAnime request failed: %r", exc)
        return None


def _allanime_search(query: str) -> list[dict[str, Any]]:
    data = _allanime_gql("search", {"search": {"allowAdult": False, "allowUnknown": False, "query": query},
                                    "limit": 15, "page": 1})
    edges = (((data or {}).get("data") or {}).get("shows") or {}).get("edges") or []
    out = []
    for show in edges:
        if not isinstance(show, dict) or not show.get("_id"):
            continue
        sid = str(show["_id"])
        out.append(_result({"id": sid, "title": show.get("name") or sid,
                            "url": f"{ALLANIME_WEB_BASE}/anime/{sid}",
                            "cover": show.get("thumbnail") or "", "source": "AllAnime"}, "allanime"))
    return [row for row in out if row]


def _allanime_series(sid: str) -> dict[str, Any] | None:
    data = _allanime_gql("show", {"showId": sid})
    show = (((data or {}).get("data") or {}).get("show") or {})
    if not show:
        return None
    detail = show.get("availableEpisodesDetail") or {}
    numbers = detail.get("sub") or detail.get("dub") or detail.get("raw") or []
    try:
        numbers = sorted(numbers, key=lambda value: float(value))
    except (TypeError, ValueError):
        numbers = sorted(numbers, key=str)
    return {"id": sid, "title": _clean(show.get("name") or sid),
            "cover": show.get("thumbnail") or "",
            "episodes": [{"num": str(number), "title": f"Episode {number}",
                          "url": f"{ALLANIME_WEB_BASE}/watch/{sid}/{number}"} for number in numbers]}


def _allanime_sources(sid: str, episode: str) -> list[str]:
    data = _allanime_gql("episode", {"showId": sid, "episodeString": str(episode)})
    item = (((data or {}).get("data") or {}).get("episode") or {})
    out = []
    for source in item.get("sourceUrls") or []:
        if not isinstance(source, dict):
            continue
        raw = str(source.get("sourceUrl") or "")
        if raw.startswith("--"):
            try:
                raw = bytes.fromhex(raw[2:]).decode("utf-8", "ignore")
            except ValueError:
                pass
        if raw.startswith("http") and raw not in out:
            out.append(raw)
    page = f"{ALLANIME_WEB_BASE}/watch/{sid}/{episode}"
    return out or [page]


def _pahe_get(params: dict[str, Any]) -> dict[str, Any] | None:
    """Query the primary AnimePahe API, retaining its public mirrors as fallback."""
    for base in ANIMEPAHE_MIRRORS:
        try:
            response = requests.get(
                f"{base}/api", params=params,
                headers={**HEADERS, "Referer": f"{base}/", "Cookie": "__ddg2_=1"},
                timeout=15,
            )
            if response.status_code != 200:
                continue
            data = response.json()
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


def _pahe_search(query: str) -> list[dict[str, Any]]:
    data = _pahe_get({"m": "search", "q": query}) or {}
    out = []
    for item in (data.get("data") or [])[:15]:
        session = item.get("session")
        if not session:
            continue
        poster = item.get("poster") or item.get("cover") or ""
        row = _result({"id": f"pahe:{session}", "title": item.get("title") or session,
                       "url": f"{ANIMEPAHE_BASE}/anime/{session}",
                       "cover": urljoin(ANIMEPAHE_BASE, poster) if poster else "",
                       "source": "AnimePahe"}, "animepahe")
        if row:
            out.append(row)
    return out


def _pahe_series(session: str) -> dict[str, Any] | None:
    episodes = []
    title = ""
    cover = ""
    for page in range(1, 6):
        data = _pahe_get({
            "m": "release", "id": session, "sort": "episode_asc", "page": page,
        }) or {}
        rows = data.get("data") or []
        if not rows:
            break
        for item in rows:
            title = title or _clean(item.get("anime_title") or item.get("animeTitle") or item.get("series_title"))
            poster = item.get("poster") or item.get("cover") or item.get("image") or ""
            cover = cover or (urljoin(ANIMEPAHE_BASE, poster) if poster else "")
            number = str(item.get("episode") or len(episodes) + 1)
            episodes.append({"num": number, "title": f"Episode {number}",
                             "url": f"{ANIMEPAHE_BASE}/play/{session}/{item.get('session') or session}"})
        if page >= int(data.get("last_page") or 1):
            break
    return {"id": f"pahe:{session}", "title": title or session, "cover": cover, "episodes": episodes}


def adult_enabled() -> bool:
    """Return the global catalog switch, failing closed if config is unavailable."""
    try:
        import config
        value = getattr(config, "ALLOW_ADULT", False)
        reader = getattr(config, "as_bool", None)
        if reader is not None:
            return reader(value)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return value is True or value == 1
    except Exception:
        return False


def _adult_permission(allow_adult: bool | None) -> bool:
    """Combine the owner master switch with an optional user permission.

    ``allow_adult`` is an additional restriction, not a way to override the
    owner switch.  This matters for direct catalog callers as well as Telegram:
    passing ``True`` must never re-enable adult sources while the master is off.
    """
    if not adult_enabled():
        return False
    return True if allow_adult is None else bool(allow_adult)


async def search_site(key: str, query: str, allow_adult: bool | None = None) -> list[dict[str, Any]]:
    """Search one source without allowing a bad site to break the others.

    Provider-backed rows deliberately keep ``catalog=False``.  Telegram's
    existing namespaced-id callback then uses the provider episode list and
    provider downloader, rather than sending a provider result through the
    generic catalog scraper.
    """
    query = _clean(query)
    if not query:
        return []
    key = (key or "").strip()
    site = anime_sites.SITES.get(key)
    if site and site.adult and not _adult_permission(allow_adult):
        return []
    if site is not None and not getattr(site, "enabled", True):
        return SearchBatch([], error="disabled: " + (getattr(site, "disabled_reason", "") or "source disabled"))
    provider_keys = _provider_source_keys()
    legacy_keys = _legacy_source_keys()
    provider_backed = key in provider_keys or key in legacy_keys
    cache_key = None
    if site is not None and not provider_backed:
        cache_key = ("search", key, query.casefold(), id(anime_sites.SITES),
                     id(site.search), bool(site.adult))
        hit, cached = _cache_get(cache_key)
        if hit:
            return SearchBatch(list(cached))
    try:
        if key in provider_keys:
            from anime_sources import search_provider
            from anime_sources.base import SOURCE_NAMES

            # Keep compatibility with older provider adapters and test doubles
            # that only accept the original two positional arguments.
            import inspect
            try:
                parameters = inspect.signature(search_provider).parameters.values()
                strict = any(
                    p.name == "raise_errors" or p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in parameters
                )
            except (TypeError, ValueError):
                strict = True
            if strict:
                rows = await _in_pool(
                    search_provider, key, query, raise_errors=True)
            else:
                rows = await _in_pool(search_provider, key, query)
            rows = [
                {**raw, "source": SOURCE_NAMES.get(key, key), "provider": key,
                 "catalog": False}
                for raw in rows or [] if isinstance(raw, dict)
            ]
        elif key in legacy_keys:
            from .search import search_anime

            rows = await _in_pool(search_anime, query, key)
            rows = [
                {**raw, "source": key, "provider": key, "catalog": False}
                for raw in rows or [] if isinstance(raw, dict)
            ]
        elif key == "allanime":
            # Retained for callers that explicitly use the old private
            # adapter; normal AllAnime searches take the provider branch above.
            rows = await _in_pool(_allanime_search, query)
        elif key == "animepahe":
            rows = await _in_pool(_pahe_search, query)
        elif site is not None:
            rows = await anime_sites.search_site(key, query)
        else:
            return []
    except Exception as exc:
        log.debug("search %s failed: %r", key, exc)
        if key in anime_sites.SITES:
            anime_sites.mark_bad(key)
        return SearchBatch([], error=_search_error(exc))
    out, seen = [], set()
    for raw in rows or []:
        row = _result(raw, key)
        if not row:
            continue
        if provider_backed:
            row.update({
                "catalog": False,
                "provider": key,
                "source": raw.get("source") or key,
                "type": raw.get("type") or "ANIME",
            })
        marker = (_search_text(row["title"]), row["source"].lower(), row["id"])
        if marker not in seen:
            seen.add(marker)
            out.append(row)
    if key in anime_sites.SITES:
        if out:
            anime_sites.mark_good(key)
        else:
            anime_sites.mark_bad(key)
    out = out[:40]
    if cache_key is not None:
        # Cache successful non-empty rows for a short TTL.  Empty results are
        # only cached briefly so a source that recovers is picked up quickly.
        _cache_set(cache_key, out, SEARCH_CACHE_TTL if out else 20.0)
    return out


def _search_text(value: Any) -> str:
    """Normalize titles for relevance matching without losing Unicode titles."""
    import unicodedata
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"\w+", value, flags=re.UNICODE))


def _metadata_score(row: dict[str, Any]) -> int:
    """Prefer richer result cards when relevance is otherwise tied."""
    score = 0
    if row.get("cover") or row.get("poster"):
        score += 2
    if row.get("description"):
        score += 1
    if row.get("year"):
        score += 1
    if row.get("rating"):
        score += 1
    if row.get("episode_count"):
        score += 1
    if row.get("genres"):
        score += 1
    return score


def rank_search_results(query: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank exact/prefix/phrase matches before loose token matches.

    The old ranker treated every non-prefix result as equally relevant.  Token
    coverage makes queries such as ``one piece`` prefer titles containing both
    words, while the stable source/title tie-breakers keep pages deterministic.
    """
    query_key = _search_text(query)
    tokens = query_key.split()

    def rank(row):
        title = _search_text(row.get("title"))
        if not query_key:
            tier = 0
            coverage = 1.0
        elif title == query_key:
            tier, coverage = 0, 1.0
        elif title.startswith(query_key):
            tier, coverage = 1, 1.0
        elif query_key in title:
            tier, coverage = 2, 1.0
        else:
            matched = sum(token in title for token in tokens)
            coverage = matched / len(tokens) if tokens else 0.0
            if tokens and matched == len(tokens):
                tier = 3
            elif matched:
                tier = 4
            else:
                tier = 5
        return (
            tier, -coverage, abs(len(title) - len(query_key)),
            -_metadata_score(row), len(title),
            str(row.get("source") or row.get("site") or ""),
            str(row.get("id") or ""),
        )

    return sorted(rows, key=rank)


async def search_all(query: str, keys: list[str] | None = None,
                     deadline: float = SEARCH_DEADLINE,
                     allow_adult: bool | None = None, progress=None,
                     on_found=None, on_source=None) -> list[dict[str, Any]]:
    """Search sources concurrently and optionally stream each completion.

    ``progress(done, total)`` reports source completions, ``on_source(key,
    outcome, done, total)`` identifies the source that finished, and
    ``on_found(fresh_rows, total_rows)`` publishes new results immediately.
    Callbacks may be synchronous or async and are isolated from the search.
    With ``on_found`` the result order is completion order: Telegram has already
    shown those rows, so re-ranking them later would invalidate ``anime_ix_*``
    buttons.  Non-streaming callers retain the relevance-ranked result order.
    """
    query = _clean(query)
    if not query:
        return []
    enabled = _adult_permission(allow_adult)
    provider_keys = _provider_source_keys()
    legacy_keys = _legacy_source_keys()
    all_available = provider_keys + [
        key for key, site in anime_sites.SITES.items()
        if (enabled or not site.adult) and getattr(site, "enabled", True)
        and key not in provider_keys + legacy_keys
    ] + [
        key for key in legacy_keys
        if enabled or not getattr(anime_sites.SITES.get(key), "adult", False)
    ]
    all_available = list(dict.fromkeys(all_available))
    # The default search is a true all-installed-source race, including the
    # legacy adapters.  Explicit keys still provide the focused single-source
    # flow used by direct episode links and owner diagnostics.
    available = all_available
    # Preserve the caller's order for explicit selections and remove duplicates.
    wanted = list(dict.fromkeys(keys or available))
    wanted = [key for key in wanted if key in available]
    if not wanted:
        return []
    if keys:
        active = wanted
    else:
        priority = getattr(anime_sites, "PRIORITY", [])

        def source_order(key):
            # Keep the established engine primaries first, then interleave the
            # remaining providers with the generic priority list.  Giving all
            # providers the first 12 lanes would starve catalog-only sources
            # when those providers are blocked.
            primary = key in {"allanime", "animepahe", "hianime"}
            special = 0 if primary else 1
            try:
                rank = (provider_keys.index(key) if key in provider_keys
                        else priority.index(key))
            except ValueError:
                rank = len(priority)
            return (anime_sites.health_rank(key), special, rank, key)

        wanted.sort(key=source_order)
        healthy = [key for key in wanted if not anime_sites.is_down(key)]
        active = healthy or wanted

    loop = asyncio.get_running_loop()
    out, seen = [], set()
    source_errors = []
    done = 0
    callback_tasks = set()

    def callback_done(task):
        callback_tasks.discard(task)
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except Exception:
            exc = None
        if exc is not None:
            log.debug("search progress callback failed: %r", exc)

    async def notify(callback, *args):
        if callback is None:
            return
        try:
            result = callback(*args)
            if asyncio.iscoroutine(result):
                # Do not let a slow Telegram edit consume the provider
                # deadline.  The tasks are drained before search_all returns,
                # so callback state is still complete for the caller.
                task = asyncio.create_task(result)
                callback_tasks.add(task)
                task.add_done_callback(callback_done)
        except Exception as exc:
            # A deleted Telegram status message must not cancel a search.
            log.debug("search progress callback failed: %r", exc)

    # Publish the real active-source total even if every request times out.
    # Start the source deadline afterwards: a slow Telegram edit is not a
    # provider timeout and must not consume the search window.
    await notify(progress, 0, len(active))
    end = loop.time() + max(0.1, float(deadline))

    async def one(key: str, timeout: float):
        try:
            return await asyncio.wait_for(
                search_site(key, query, allow_adult=enabled), max(0.05, timeout)
            )
        except Exception as exc:
            return SearchBatch([], error=_search_error(exc))

    async def run_queue(queue: list[str], queue_end: float):
        nonlocal done
        pending = {}
        lanes = max(1, int(SEARCH_LANES))
        try:
            while queue or pending:
                # Launch as soon as a lane frees up.  Each request gets the
                # smaller of SEARCH_TIMEOUT and the remaining global deadline,
                # so one slow source never consumes another source's turn.
                while queue and len(pending) < lanes:
                    left = queue_end - loop.time()
                    if left <= 0:
                        break
                    key = queue.pop(0)
                    task = asyncio.create_task(one(key, min(SEARCH_TIMEOUT, left)))
                    pending[task] = key
                if not pending:
                    break
                left = queue_end - loop.time()
                if left <= 0:
                    break
                finished, _ = await asyncio.wait(
                    set(pending), timeout=left, return_when=asyncio.FIRST_COMPLETED
                )
                if not finished:
                    break
                for task in finished:
                    key = pending.pop(task)
                    try:
                        rows = task.result()
                        if rows is None:
                            rows = []
                    except Exception as exc:
                        rows = SearchBatch([], error=_search_error(exc))
                    error = getattr(rows, "error", None)
                    if error:
                        source_errors.append(f"{key}: {error}")
                    rows = [
                        row for row in rows
                        if isinstance(row, dict) and row.get("title") and row.get("id")
                    ]
                    if on_found is not None:
                        rows = rank_search_results(query, rows)
                    done += 1
                    outcome = (
                        f"error: {error}" if error
                        else f"{len(rows)} found" if rows else "no results"
                    )
                    await notify(on_source, key, outcome, done, len(active))
                    await notify(progress, done, len(active))
                    fresh = []
                    for row in rows:
                        marker = (
                            _search_text(row["title"]),
                            str(row.get("source") or "").lower(),
                            str(row["id"]),
                        )
                        if marker not in seen:
                            seen.add(marker)
                            out.append(row)
                            fresh.append(row)
                    if fresh and on_found is not None:
                        await notify(on_found, fresh, len(out))
        finally:
            for task in pending:
                if not task.done():
                    task.cancel()

    # One priority-ordered queue with SEARCH_LANES concurrent workers.  Every
    # source gets a chance within the shared deadline (no fixed first/tail
    # split that starved later sources once the registry grew past 100).
    await run_queue(list(active), end)
    # Async progress callbacks (notably Telegram edits) are allowed to finish
    # after the source deadline, but never after the search result is returned.
    while callback_tasks:
        await asyncio.gather(*list(callback_tasks), return_exceptions=True)
    if on_found is None:
        out = rank_search_results(query, out)
        out = _diverse_cap(out, 150)
    return SearchBatch(out[:150], errors=source_errors)


def _diverse_cap(rows: list[dict[str, Any]], limit: int = 150,
                 per_source: int = 2) -> list[dict[str, Any]]:
    """Keep the ranked order but guarantee every contributing source is visible.

    With 100+ sources a flat top-N cut can drop an entire source that returned
    good but slightly longer titles.  Reserve the first ``per_source`` rows of
    each site before filling the remaining slots in rank order.
    """
    if len(rows) <= limit:
        return rows
    counts: dict[str, int] = {}
    picked: set[int] = set()
    for index, row in enumerate(rows):
        site = str(row.get("site") or row.get("source") or "")
        if counts.get(site, 0) < per_source:
            counts[site] = counts.get(site, 0) + 1
            picked.add(index)
            if len(picked) >= limit:
                break
    if len(picked) < limit:
        for index in range(len(rows)):
            if index not in picked:
                picked.add(index)
                if len(picked) >= limit:
                    break
    return [row for index, row in enumerate(rows) if index in picked]


async def series(sid: str, allow_adult: bool | None = None) -> dict[str, Any] | None:
    """Resolve a source-qualified series id to title, cover and episodes.

    Telegram callers pass the effective per-user permission after authorizing
    the selection.  Other callers retain the global catalog kill switch.
    """
    if not sid:
        return None
    if sid == "allanime" or (":" not in sid and sid.isdigit()):
        return await _in_pool(_allanime_series, sid)
    if sid.startswith("pahe:"):
        return await _in_pool(_pahe_series, sid[5:])
    site = anime_sites.find_site(sid)
    enabled = _adult_permission(allow_adult)
    if site and site.adult and not enabled:
        return None
    if site is not None and not getattr(site, "enabled", True):
        return None
    cache_key = ("series", sid, enabled, id(site.series) if site else 0)
    hit, cached = _cache_get(cache_key)
    if hit:
        return dict(cached) if cached else None
    info = await anime_sites.series_for(sid)
    if not info:
        return None
    info = dict(info)
    info["id"] = sid
    if site:
        info["adult"] = bool(info.get("adult") or site.adult)
        info.setdefault("source", site.name)
    info["episodes"] = [dict(row) for row in (info.get("episodes") or []) if row.get("url")]
    # Metadata/poster normalization for cards and detail pages.
    cover = info.get("cover") or info.get("poster") or info.get("image") or ""
    if cover:
        info["cover"] = cover
        info["poster"] = cover
    if info["episodes"]:
        info["episode_count"] = len(info["episodes"])
    _cache_set(cache_key, info, SERIES_CACHE_TTL)
    return info


async def episode_sources(sid: str, episode: str,
                          allow_adult: bool | None = None) -> list[str]:
    """Return direct media URLs and/or embed pages for one episode.

    The adult check is repeated here, rather than only in search/series, so a
    crafted catalog URL cannot bypass the global or per-user gate.
    """
    enabled = _adult_permission(allow_adult)
    site = anime_sites.find_site(sid)
    if site and site.adult and not enabled:
        return []
    if sid.startswith("pahe:"):
        info = await series(sid, allow_adult=enabled)
        match = next((row for row in (info or {}).get("episodes", [])
                      if str(row.get("num")) == str(episode)), None)
        return [match["url"]] if match and match.get("url") else []
    if sid == "allanime" or (":" not in sid and sid.isdigit()):
        return await _in_pool(_allanime_sources, sid, str(episode))
    if site is None:
        return []
    if not getattr(site, "enabled", True):
        return []
    cache_key = ("sources", sid, str(episode), enabled, id(site.sources))
    hit, cached = _cache_get(cache_key)
    if hit:
        return list(cached)
    found = await anime_sites.streams_for(sid, str(episode))
    if found:
        ranked = rank_streams([str(url) for url in found if str(url).startswith("http")])
        _cache_set(cache_key, ranked, SOURCES_CACHE_TTL)
        return ranked
    info = await series(sid, allow_adult=enabled)
    match = next((row for row in (info or {}).get("episodes", [])
                  if str(row.get("num")) == str(episode)), None)
    fallback = [match["url"]] if match and match.get("url") else []
    if fallback:
        _cache_set(cache_key, fallback, SOURCES_CACHE_TTL)
    return fallback


_QUALITY_RX = re.compile(r"(2160|1440|1080|720|480|360|4k|fhd|hd|sd)", re.I)
_STREAM_QUALITY_SCORE = {
    "2160": 6, "4k": 6, "1440": 5, "1080": 5, "fhd": 5, "720": 4,
    "hd": 3, "480": 3, "360": 2, "sd": 1,
}


def stream_quality(url: str) -> str:
    """Best-effort quality label from a media URL (empty when unknown)."""
    match = _QUALITY_RX.search(str(url or "").lower())
    return match.group(1).upper() if match else ""


def _stream_rank_key(url: str) -> tuple:
    low = str(url or "").lower()
    direct = any(ext in low for ext in (".m3u8", ".mp4", ".webm"))
    hls = ".m3u8" in low
    embed = any(x in low for x in ("/embed", "/e/", "player", "/play"))
    quality = _STREAM_QUALITY_SCORE.get(stream_quality(low).lower(), 0)
    return (1 if direct else 0, 1 if hls else 0, quality, 0 if embed else 1,
            -len(low), low)


def rank_streams(urls: list[str]) -> list[str]:
    """Deduplicate and rank playable URLs: direct HLS/MP4, best quality first.

    URLs are HTML-unescaped (``&amp;`` appears in scraped iframes), known ad and
    chat/recaptcha hosts are dropped, and near-duplicate query variants are
    folded so a noisy source cannot fill the fallback list with one stream.
    """
    import html as _html

    out, seen, seen_base = [], set(), set()
    for raw in urls or []:
        url = _html.unescape(str(raw or "")).strip()
        if not url.startswith("http") or any(ch in url for ch in ('"', "'", " ", "\n")):
            continue
        low = url.lower()
        if any(host in low for host in (
                "adsterra", "propellerads", "popcash", "exoclick", "juicyads",
                "hilltopads", "onclickads", "doubleclick", "googletagmanager",
                "adtng.com", "a-ads.com", "cbox.ws", "recaptcha", "about:blank")):
            continue
        base = low.split("?", 1)[0].rstrip("/")
        if url in seen or base in seen_base:
            continue
        seen.add(url)
        seen_base.add(base)
        out.append(url)
    out.sort(key=_stream_rank_key, reverse=True)
    return out[:24]


def catalog_series_url(sid: str) -> str:
    """A private routing URL for the series/episode browser."""
    return f"catalog://{quote(str(sid), safe='')}"


def catalog_url(sid: str, episode: str) -> str:
    """A private routing URL understood by the legacy download facade."""
    return f"catalog://{quote(str(sid), safe='')}/{quote(str(episode), safe='')}"


def parse_catalog_url(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or not value.startswith("catalog://"):
        return None
    raw = value[len("catalog://"):]
    sid, separator, episode = raw.partition("/")
    if not separator:
        return None
    return unquote(sid), unquote(episode)


def _quality_format(quality: str) -> str:
    value = str(quality or "auto").lower()
    if value in ("auto", "best", "all", ""):
        return "bv*+ba/b"
    digits = re.sub(r"\D", "", value)
    height = int(digits) if digits else 720
    return f"bv*[height<={height}]+ba/b[height<={height}]/b"


def _is_direct_file(url: str) -> bool:
    return urlsplit(url).path.lower().endswith((".mp4", ".webm", ".mkv", ".mov", ".avi"))


def _aria2_download(url: str, folder: Path, headers: dict[str, str],
                    progress: Callable[[dict], None] | None = None) -> Path | None:
    """Segmented direct-file download through the system aria2c binary."""
    executable = shutil.which("aria2c")
    if not executable or not _is_direct_file(url):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlsplit(url).path).suffix or ".mp4"
    output = folder / f"video{suffix}"
    command = [
        executable, "--continue=true", "--allow-overwrite=true",
        "--auto-file-renaming=false", "--max-connection-per-server=8",
        "--split=8", "--min-split-size=1M", "--console-log-level=warn",
        "--dir", str(folder), "--out", output.name,
    ]
    for key, value in (headers or {}).items():
        if value:
            command.append(f"--header={key}: {value}")
    command.append(url)
    if progress:
        progress({"status": "Downloading with 8 connections", "title": url})
    try:
        result = subprocess.run(command, capture_output=True, timeout=900)
    except Exception as exc:
        raise RuntimeError(f"aria2c failed: {exc}") from exc
    if result.returncode != 0 or not output.exists() or output.stat().st_size <= 1024:
        detail = result.stderr.decode("utf-8", "ignore")[-300:]
        raise RuntimeError(f"aria2c could not download the file: {detail}")
    if progress:
        progress({"finished": True, "filename": str(output), "title": url})
    return output


def _ffmpeg_download(url: str, folder: Path) -> Path | None:
    executable = shutil.which("ffmpeg")
    if not executable or not any(marker in url.lower() for marker in (".m3u8", ".mpd")):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "video.mp4"
    result = subprocess.run([executable, "-y", "-loglevel", "error", "-i", url,
                             "-c", "copy", str(output)], capture_output=True, timeout=900)
    if result.returncode != 0 or not output.exists() or output.stat().st_size <= 1024:
        raise RuntimeError("ffmpeg could not download the HLS stream")
    return output


def _download_blocking(url: str, folder: Path, quality: str, headers: dict[str, str],
                       progress: Callable[[dict], None] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if _is_direct_file(url):
        try:
            direct = _aria2_download(url, folder, headers, progress)
            if direct:
                return direct
        except Exception as exc:
            log.debug("Aria2c direct download failed; trying yt-dlp: %r", exc)
    if any(marker in url.lower() for marker in (".m3u8", ".mpd")):
        try:
            direct = _ffmpeg_download(url, folder)
            if direct:
                return direct
        except Exception as exc:
            log.debug("ffmpeg HLS download failed; trying yt-dlp: %r", exc)
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("yt-dlp is required for this stream") from exc

    def hook(state):
        if not progress:
            return
        if state.get("status") == "downloading":
            total = state.get("total_bytes") or state.get("total_bytes_estimate") or 0
            downloaded = state.get("downloaded_bytes") or 0
            percent = (downloaded / total * 100) if total else 0
            progress({"percent": f"{percent:.1f}%", "downloaded": str(downloaded),
                      "total": str(total), "speed": state.get("speed") or "—",
                      "title": state.get("title") or url})
        elif state.get("status") == "finished":
            progress({"finished": True, "filename": state.get("filename") or "",
                      "title": state.get("title") or url})

    options = {
        "format": _quality_format(quality), "outtmpl": str(folder / "%(title).100s.%(ext)s"),
        "quiet": True, "no_warnings": True, "noplaylist": True, "retries": 4,
        "fragment_retries": 8, "concurrent_fragment_downloads": 8,
        "http_headers": headers or HEADERS,
        "merge_output_format": "mp4" if shutil.which("ffmpeg") else "mkv",
        "progress_hooks": [hook],
    }
    if shutil.which("aria2c"):
        options["external_downloader"] = "aria2c"
        options["external_downloader_args"] = ["-x", "8", "-s", "8", "-k", "1M"]
    with yt_dlp.YoutubeDL(options) as downloader:
        downloader.download([url])
    candidates = [p for p in folder.iterdir() if p.is_file() and p.stat().st_size > 1024
                  and p.suffix.lower() not in (".part", ".ytdl", ".tmp")]
    if not candidates:
        raise RuntimeError("download produced no video")
    return max(candidates, key=lambda p: p.stat().st_size)


async def download_episode(sid: str, episode: str, quality: str = "auto", title: str = "",
                           progress: Callable[[dict], None] | None = None,
                           allow_adult: bool | None = None) -> Path:
    """Download one episode, trying each extracted source until one works."""
    sources = await episode_sources(sid, str(episode), allow_adult=allow_adult)
    if not sources:
        raise RuntimeError("no playable source found")
    try:
        import config
        root = Path(config.DOWNLOAD_DIR)
    except Exception:
        root = Path("downloads")
    folder = root / re.sub(r"[^A-Za-z0-9_.-]", "_", f"{sid}_{episode}")[:140]
    errors = []
    for url in sources[:8]:
        try:
            headers = dict(HEADERS)
            headers["Referer"] = url if not urlsplit(url).path.endswith((".mp4", ".m3u8", ".webm")) else ""
            return await asyncio.to_thread(_download_blocking, url, folder, quality, headers, progress)
        except Exception as exc:
            errors.append(str(exc))
            log.debug("source failed for %s episode %s: %r", sid, episode, exc)
    raise RuntimeError(errors[-1] if errors else "no playable source found")


def engine_status() -> list[dict[str, Any]]:
    """Installed download engines shown in the premium status menu."""
    return [
        {"name": "Aria2c", "installed": bool(shutil.which("aria2c")), "mode": "8-way segmented direct/HLS"},
        {"name": "yt-dlp", "installed": bool(shutil.which("yt-dlp") or _python_module("yt_dlp")), "mode": "HLS, DASH and embed pages"},
        {"name": "FFmpeg", "installed": bool(shutil.which("ffmpeg")), "mode": "HLS remux and MP4/MKV output"},
        {"name": "N_m3u8DL-RE", "installed": Path("binary/N_m3u8DL-RE").exists(), "mode": "legacy scrapers"},
    ]


def _python_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def is_adult_id(sid: str) -> bool:
    """Whether a source-qualified catalog id belongs to an 18+ source."""
    if not isinstance(sid, str):
        return False
    prefix = sid.split(":", 1)[0]
    site = anime_sites.SITES.get(prefix)
    return bool(site and site.adult)


def is_adult_url(value: str) -> bool:
    """Whether a private catalog series/episode URL targets an 18+ source."""
    if not isinstance(value, str) or not value.startswith("catalog://"):
        return False
    raw = value[len("catalog://"):].strip("/")
    sid = unquote(raw.split("/", 1)[0])
    return is_adult_id(sid)


def source_rows(include_adult: bool = True) -> list[dict[str, Any]]:
    """Serializable source catalog for /sources and settings menus.

    Include the maintained providers and the two legacy sources as selectable
    keys too.  Otherwise a setting such as ``hianime`` or ``animetsu`` is
    silently discarded by the search handler's validity check.
    """
    from anime_sources.base import SOURCE_NAMES

    rows = []
    seen = set()

    def add(key: str, name: str, adult: bool = False, base_url: str = "",
            enabled: bool = True, reason: str = ""):
        if key in seen or (not include_adult and adult):
            return
        seen.add(key)
        state = "disabled" if not enabled else anime_sites.health_state(key)
        rows.append({"key": key, "name": name, "adult": bool(adult),
                     "base_url": base_url, "enabled": bool(enabled),
                     "disabled": not enabled, "disabled_reason": reason,
                     "status": state, "health": state,
                     "health_rank": 2 if not enabled else anime_sites.health_rank(key)})

    for key in _provider_source_keys():
        site = anime_sites.SITES.get(key)
        add(key, SOURCE_NAMES.get(key, key),
            base_url=ALLANIME_WEB_BASE if key == "allanime" else
            ANIMEPAHE_BASE if key == "animepahe" else "",
            enabled=bool(getattr(site, "enabled", True)),
            reason=str(getattr(site, "disabled_reason", "") or ""))
    for key, site in anime_sites.SITES.items():
        if key not in seen:
            add(key, site.name, site.adult, site.base_url,
                getattr(site, "enabled", True),
                getattr(site, "disabled_reason", ""))
    for key in _legacy_source_keys():
        add(key, SOURCE_NAMES.get(key, key))
    return rows


def source_health() -> dict[str, Any]:
    """Counts for UI health badges (enabled/disabled/good/shaky/down)."""
    rows = source_rows(include_adult=True)
    enabled = [r for r in rows if r.get("enabled", True)]
    return {
        "total": len(rows),
        "enabled": len(enabled),
        "disabled": len(rows) - len(enabled),
        "good": sum(1 for r in enabled if r.get("status") == "good"),
        "shaky": sum(1 for r in enabled if r.get("status") == "shaky"),
        "down": sum(1 for r in enabled if r.get("status") == "down"),
        "adult": sum(1 for r in rows if r.get("adult")),
        "cache": cache_stats(),
    }
