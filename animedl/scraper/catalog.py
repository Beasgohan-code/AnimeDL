"""Unified anime search, episode lookup and download facade.

The per-site implementations live in :mod:`anime_sites`.  This module keeps
that catalog separate from Telegram and from the legacy Anikoto/AnimeSalt
scrapers, while giving the bot one consistent result shape.
"""
from __future__ import annotations

import time
import asyncio
import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests

from . import site_registry as _site_registry  # loads each individual scraper module
from . import anime_sites
from .upstream_adapter import install_upstream

# Add the newer video adapters after the individual 129-site registry is loaded.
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
SEARCH_LANES = 12
SEARCH_TIMEOUT = 8.0
SEARCH_DEADLINE = 12.0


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


def _cover_url(value: Any, base: Any = None) -> str:
    """Return a usable cover URL from a string or nested AniList-style object."""
    if isinstance(value, dict):
        value = value.get("large") or value.get("medium") or value.get("url") or value.get("src") or ""
    if not isinstance(value, str) or not value.strip():
        return ""
    value = value.strip()
    if value.startswith("//"):
        return "https:" + value
    if value.startswith(("http://", "https://")):
        return value
    if isinstance(base, str) and base.startswith(("http://", "https://")):
        return urljoin(base, value)
    return ""


def _result(row: dict[str, Any], key: str | None = None) -> dict[str, Any] | None:
    if not isinstance(row, dict) or not row.get("title") or not row.get("id"):
        return None
    sid = str(row["id"])
    prefix = sid.split(":", 1)[0] if ":" in sid else key or "allanime"
    return {
        **row,
        "id": sid,
        "title": _clean(row.get("title"))[:160],
        "url": str(
            row.get("url") or row.get("canonical") or row.get("canonical_url")
            or row.get("link") or row.get("id") or ""
        ),
        "cover": _cover_url(
            row.get("cover") or row.get("poster") or row.get("thumbnail")
            or row.get("image") or row.get("cover_url") or row.get("thumb"),
            row.get("url") or row.get("canonical") or row.get("canonical_url") or row.get("link"),
        ),
        "source": _clean(row.get("source") or key or prefix),
        "site": prefix,
        "adult": bool(row.get("adult") or (
            anime_sites.SITES.get(prefix) and anime_sites.SITES[prefix].adult)),
        "type": row.get("type") or "ANIME",
        "catalog": True,
    }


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
    provider_keys = _provider_source_keys()
    legacy_keys = _legacy_source_keys()
    provider_backed = key in provider_keys or key in legacy_keys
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
                rows = await asyncio.to_thread(
                    search_provider, key, query, raise_errors=True)
            else:
                rows = await asyncio.to_thread(search_provider, key, query)
            rows = [
                {**raw, "source": SOURCE_NAMES.get(key, key), "provider": key,
                 "catalog": False}
                for raw in rows or [] if isinstance(raw, dict)
            ]
        elif key in legacy_keys:
            from .search import search_anime

            rows = await asyncio.to_thread(search_anime, query, key)
            rows = [
                {**raw, "source": key, "provider": key, "catalog": False}
                for raw in rows or [] if isinstance(raw, dict)
            ]
        elif key == "allanime":
            # Retained for callers that explicitly use the old private
            # adapter; normal AllAnime searches take the provider branch above.
            rows = await asyncio.to_thread(_allanime_search, query)
        elif key == "animepahe":
            rows = await asyncio.to_thread(_pahe_search, query)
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
        marker = (row["title"].lower(), row["source"].lower(), row["id"])
        if marker not in seen:
            seen.add(marker)
            out.append(row)
    if key in anime_sites.SITES and out:
        # Only a real answer proves the site works.  A zero-result query is
        # ambiguous, so it leaves the stored health state unchanged.
        anime_sites.mark_good(key)
    return out[:40]


def _search_text(value: Any) -> str:
    """Normalize titles for relevance matching without losing Unicode titles."""
    import unicodedata
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"\w+", value, flags=re.UNICODE))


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
            len(title), str(row.get("source") or row.get("site") or ""),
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
        if (enabled or not site.adult) and key not in provider_keys + legacy_keys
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

    async def run_batch(batch: list[str], batch_end: float):
        nonlocal done
        queue = list(batch)
        pending = {}
        try:
            while queue or pending:
                while queue and len(pending) < SEARCH_LANES:
                    left = batch_end - loop.time()
                    if left <= 0:
                        break
                    key = queue.pop(0)
                    task = asyncio.create_task(one(key, min(SEARCH_TIMEOUT, left)))
                    pending[task] = key
                if not pending:
                    break
                left = batch_end - loop.time()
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

    # Give the prioritized group a bounded first pass, then give every remaining
    # source a chance with the rest of the same deadline.  Do not stop early
    # merely because the first group found matches: a later source may own the
    # exact title the user asked for.
    first = active[:SEARCH_LANES]
    first_end = min(end, loop.time() + SEARCH_TIMEOUT)
    await run_batch(first, first_end)
    if len(active) > len(first):
        await run_batch(active[len(first):], end)
    # Async progress callbacks (notably Telegram edits) are allowed to finish
    # after the source deadline, but never after the search result is returned.
    while callback_tasks:
        await asyncio.gather(*list(callback_tasks), return_exceptions=True)
    if on_found is None:
        out = rank_search_results(query, out)
    return SearchBatch(out[:150], errors=source_errors)


async def series(sid: str, allow_adult: bool | None = None) -> dict[str, Any] | None:
    """Resolve a source-qualified series id to title, cover and episodes.

    Telegram callers pass the effective per-user permission after authorizing
    the selection.  Other callers retain the global catalog kill switch.
    """
    if not sid:
        return None
    if sid == "allanime" or (":" not in sid and sid.isdigit()):
        return await asyncio.to_thread(_allanime_series, sid)
    if sid.startswith("pahe:"):
        return await asyncio.to_thread(_pahe_series, sid[5:])
    site = anime_sites.find_site(sid)
    enabled = _adult_permission(allow_adult)
    if site and site.adult and not enabled:
        return None
    info = await anime_sites.series_for(sid)
    if not info:
        return None
    info = dict(info)
    info["id"] = sid
    if site:
        info["adult"] = bool(info.get("adult") or site.adult)
    info["episodes"] = [dict(row) for row in (info.get("episodes") or []) if row.get("url")]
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
        return await asyncio.to_thread(_allanime_sources, sid, str(episode))
    if site is None:
        return []
    found = await anime_sites.streams_for(sid, str(episode))
    if found:
        return [str(url) for url in found if str(url).startswith("http")]
    info = await series(sid, allow_adult=enabled)
    match = next((row for row in (info or {}).get("episodes", [])
                  if str(row.get("num")) == str(episode)), None)
    return [match["url"]] if match and match.get("url") else []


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


def _fmt_size(value: float) -> str:
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _is_direct_file(url: str) -> bool:
    path = urlsplit(url).path.rstrip("/").lower()
    return path.endswith((".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v", ".flv", ".ts"))


def _aria2_download(url: str, folder: Path, headers: dict[str, str],
                    progress: Callable[[dict], None] | None = None) -> Path | None:
    """Segmented direct-file download through the system aria2c binary."""
    executable = shutil.which("aria2c")
    if not executable or not _is_direct_file(url):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlsplit(url).path.rstrip("/")).suffix or ".mp4"
    output = folder / f"video{suffix}"
    command = [
        executable, "--continue=true", "--allow-overwrite=true",
        "--auto-file-renaming=false", "--max-connection-per-server=16",
        "--split=16", "--min-split-size=1M", "--console-log-level=notice",
        "--max-tries=5", "--retry-wait=2", "--file-allocation=none",
        "--summary-interval=1", "--download-result=hide",
        "--dir", str(folder), "--out", output.name,
    ]
    for key, value in (headers or {}).items():
        if value:
            command.append(f"--header={key}: {value}")
    command.append(url)
    if progress:
        progress({"status": "Downloading with 16 connections", "title": url})
    summary_re = re.compile(
        r"\[#\w+\s+([\d.]+[KMGT]?i?B)/([\d.]+[KMGT]?i?B)\((\d+(?:\.\d+)?)%\)"
        r"(?:\s+CN:\d+)?(?:\s+DL:([\d.]+[KMGT]?i?B))?"
    )
    tail = []
    try:
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="ignore", bufsize=1,
        )
        deadline = time.monotonic() + 900
        for line in proc.stdout or []:
            tail.append(line)
            if len(tail) > 10:
                tail.pop(0)
            if progress:
                clean = re.sub(r"\x1b\[[0-9;]*m", "", line)
                found = summary_re.search(clean)
                if found:
                    done = found.group(1).replace("iB", "B")
                    total = found.group(2).replace("iB", "B")
                    pct = float(found.group(3))
                    speed_raw = found.group(4)
                    payload = {"percent": f"{pct:.1f}%", "downloaded": done,
                               "total": total, "title": url}
                    if speed_raw:
                        payload["speed"] = speed_raw.replace("iB", "B") + "/s"
                    progress(payload)
            if time.monotonic() > deadline:
                proc.kill()
                raise RuntimeError("aria2c timed out")
        code = proc.wait()
    except Exception as exc:
        raise RuntimeError(f"aria2c failed: {exc}") from exc
    if code != 0 or not output.exists() or output.stat().st_size <= 1024:
        detail = "".join(tail)[-300:]
        raise RuntimeError(f"aria2c could not download the file: {detail}")
    if progress:
        progress({"finished": True, "filename": str(output), "title": url})
    return output


def _requests_download(url: str, folder: Path, headers: dict[str, str],
                       progress: Callable[[dict], None] | None = None) -> Path | None:
    """Streaming fallback download when aria2c is missing or fails."""
    if not _is_direct_file(url):
        return None
    import requests
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlsplit(url).path.rstrip("/")).suffix or ".mp4"
    output = folder / f"video{suffix}"
    merged = dict(HEADERS)
    merged.update({k: v for k, v in (headers or {}).items() if v})
    if progress:
        progress({"status": "Downloading directly", "title": url})
    started = time.monotonic()
    last_report = 0.0
    try:
        with requests.get(url, headers=merged, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(output, "wb") as handle:
                for chunk in response.iter_content(1024 * 256):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        now = time.monotonic()
                        if now - last_report >= 0.5:
                            elapsed = max(now - started, 0.01)
                            percent = (done / total * 100) if total else 0
                            progress({"percent": f"{percent:.1f}%",
                                      "downloaded": _fmt_size(done),
                                      "total": _fmt_size(total) if total else "",
                                      "speed": f"{_fmt_size(done / elapsed)}/s",
                                      "title": url})
                            last_report = now
    except Exception as exc:
        raise RuntimeError(f"direct download failed: {exc}") from exc
    if not output.exists() or output.stat().st_size <= 1024:
        raise RuntimeError("direct download produced no data")
    if progress:
        progress({"finished": True, "filename": str(output), "title": url})
    return output


def _curl_stream_download(url: str, folder: Path, headers: dict[str, str],
                          progress: Callable[[dict], None] | None = None) -> Path | None:
    """Browser-fingerprint streaming fallback for hotlink/TLS-protected files."""
    if not _is_direct_file(url):
        return None
    from curl_cffi import requests as curl_requests
    folder.mkdir(parents=True, exist_ok=True)
    suffix = Path(urlsplit(url).path.rstrip("/")).suffix or ".mp4"
    output = folder / f"video{suffix}"
    merged = dict(HEADERS)
    merged.update({k: v for k, v in (headers or {}).items() if v})
    if progress:
        progress({"status": "Downloading with browser profile", "title": url})
    started = time.monotonic()
    last_report = 0.0
    try:
        with curl_requests.get(url, headers=merged, stream=True, timeout=(10, 60),
                               impersonate="chrome124") as response:
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}")
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(output, "wb") as handle:
                for chunk in response.iter_content(1024 * 256):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        now = time.monotonic()
                        if now - last_report >= 0.5:
                            elapsed = max(now - started, 0.01)
                            percent = (done / total * 100) if total else 0
                            progress({"percent": f"{percent:.1f}%",
                                      "downloaded": _fmt_size(done),
                                      "total": _fmt_size(total) if total else "",
                                      "speed": f"{_fmt_size(done / elapsed)}/s",
                                      "title": url})
                            last_report = now
    except Exception as exc:
        raise RuntimeError(f"browser-profile download failed: {exc}") from exc
    if not output.exists() or output.stat().st_size <= 1024:
        raise RuntimeError("browser-profile download produced no data")
    if progress:
        progress({"finished": True, "filename": str(output), "title": url})
    return output


def _ffmpeg_download(url: str, folder: Path, headers: dict[str, str] | None = None,
                     progress: Callable[[dict], None] | None = None) -> Path | None:
    executable = shutil.which("ffmpeg")
    if not executable or not any(marker in url.lower() for marker in (".m3u8", ".mpd")):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "video.mp4"
    command = [executable, "-y", "-loglevel", "error",
               "-reconnect", "1", "-reconnect_streamed", "1",
               "-reconnect_delay_max", "5"]
    merged = {k: v for k, v in (headers or {}).items() if v}
    if merged:
        command.extend(["-headers", "".join(f"{k}: {v}\r\n" for k, v in merged.items())])
    command.extend(["-i", url, "-c", "copy", str(output)])
    if progress:
        progress({"status": "Downloading HLS stream", "title": url})
    result = subprocess.run(command, capture_output=True, timeout=900)
    if result.returncode != 0 or not output.exists() or output.stat().st_size <= 1024:
        raise RuntimeError("ffmpeg could not download the HLS stream")
    if progress:
        progress({"finished": True, "filename": str(output), "title": url})
    return output


def _nm3u8dl_download(url: str, folder: Path) -> Path | None:
    """DASH/HLS fallback through N_m3u8DL-RE when the binary is installed."""
    executable = shutil.which("N_m3u8DL-RE")
    if not executable:
        local = Path("binary/N_m3u8DL-RE")
        executable = str(local) if local.exists() else None
    if not executable or not any(m in url.lower() for m in (".m3u8", ".mpd")):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [executable, url, "--save-dir", str(folder), "--save-name", "video",
             "--auto-select", "--download-retry-count", "5", "--no-log"],
            capture_output=True, timeout=900,
        )
    except Exception as exc:
        raise RuntimeError(f"N_m3u8DL-RE failed: {exc}") from exc
    candidates = [p for p in folder.iterdir() if p.is_file() and p.stat().st_size > 1024
                  and p.suffix.lower() in (".mp4", ".mkv", ".ts", ".m4s")]
    if result.returncode != 0 or not candidates:
        raise RuntimeError("N_m3u8DL-RE could not download the stream")
    return max(candidates, key=lambda p: p.stat().st_size)


def _download_blocking(url: str, folder: Path, quality: str, headers: dict[str, str],
                       progress: Callable[[dict], None] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if _is_direct_file(url):
        try:
            direct = _aria2_download(url, folder, headers, progress)
            if direct:
                return direct
        except Exception as exc:
            log.debug("Aria2c direct download failed; trying direct stream: %r", exc)
        try:
            direct = _requests_download(url, folder, headers, progress)
            if direct:
                return direct
        except Exception as exc:
            log.debug("Direct stream failed; trying browser profile: %r", exc)
        try:
            direct = _curl_stream_download(url, folder, headers, progress)
            if direct:
                return direct
        except Exception as exc:
            log.debug("Browser profile stream failed; trying yt-dlp: %r", exc)
    if any(marker in url.lower() for marker in (".m3u8", ".mpd")):
        try:
            direct = _ffmpeg_download(url, folder, headers, progress)
            if direct:
                return direct
        except Exception as exc:
            log.debug("ffmpeg HLS download failed; trying N_m3u8DL-RE: %r", exc)
        try:
            direct = _nm3u8dl_download(url, folder)
            if direct:
                return direct
        except Exception as exc:
            log.debug("N_m3u8DL-RE failed; trying yt-dlp: %r", exc)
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
        "quiet": True, "no_warnings": True, "noplaylist": True, "retries": 6,
        "fragment_retries": 12, "concurrent_fragment_downloads": 16,
        "socket_timeout": 25, "impersonate": "chrome",
        "extractor_args": {"generic": {"impersonate": ["chrome"]}},
        "http_headers": headers or HEADERS,
        "merge_output_format": "mp4" if shutil.which("ffmpeg") else "mkv",
        "progress_hooks": [hook],
    }
    if shutil.which("aria2c"):
        options["external_downloader"] = "aria2c"
        options["external_downloader_args"] = ["-x", "16", "-s", "16", "-k", "1M"]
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
    site = anime_sites.SITES.get(str(sid).split(":", 1)[0])
    base_ref = (getattr(site, "base_url", "") or "") if site else ""
    attempts = list(sources[:12])
    for index, url in enumerate(attempts, 1):
        try:
            if progress and index > 1:
                progress({
                    "status": f"Trying next source ({index}/{len(attempts)})…",
                    "title": title or f"{sid} {episode}",
                })
            headers = dict(HEADERS)
            direct_url = urlsplit(url).path.rstrip("/").lower().endswith(
                (".mp4", ".m3u8", ".webm", ".mpd", ".mkv", ".m4v", ".flv", ".ts"))
            headers["Referer"] = base_ref or ("" if direct_url else url)
            if base_ref:
                try:
                    headers["Origin"] = base_ref.rstrip("/")
                except Exception:
                    pass
            return await asyncio.to_thread(_download_blocking, url, folder, quality, headers, progress)
        except Exception as exc:
            errors.append(str(exc))
            log.debug("source failed for %s episode %s: %r", sid, episode, exc)
    raise RuntimeError(errors[-1] if errors else "no playable source found")


def engine_status() -> list[dict[str, Any]]:
    """Installed download engines shown in the premium status menu."""
    return [
        {"name": "Aria2c", "installed": bool(shutil.which("aria2c")), "mode": "16-way segmented direct/HLS"},
        {"name": "yt-dlp", "installed": bool(shutil.which("yt-dlp") or _python_module("yt_dlp")), "mode": "HLS, DASH and embed pages"},
        {"name": "gallery-dl", "installed": bool(shutil.which("gallery-dl") or _python_module("gallery_dl")), "mode": "image galleries and albums"},
        {"name": "curl_cffi", "installed": _python_module("curl_cffi"), "mode": "browser TLS fingerprint fallback"},
        {"name": "FFmpeg", "installed": bool(shutil.which("ffmpeg")), "mode": "HLS remux and MP4/MKV output"},
        {"name": "N_m3u8DL-RE", "installed": bool(shutil.which("N_m3u8DL-RE")) or Path("binary/N_m3u8DL-RE").exists(), "mode": "HLS/DASH fallback"},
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

    def add(key: str, name: str, adult: bool = False, base_url: str = ""):
        if key in seen or (not include_adult and adult):
            return
        seen.add(key)
        rows.append({"key": key, "name": name, "adult": bool(adult),
                     "base_url": base_url})

    for key in _provider_source_keys():
        add(key, SOURCE_NAMES.get(key, key),
            base_url=ALLANIME_WEB_BASE if key == "allanime" else
            ANIMEPAHE_BASE if key == "animepahe" else "")
    for key, site in anime_sites.SITES.items():
        if key not in seen:
            add(key, site.name, site.adult, site.base_url)
    for key in _legacy_source_keys():
        add(key, SOURCE_NAMES.get(key, key))
    return rows
