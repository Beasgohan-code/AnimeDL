# ============================================================================
#  AnimeDL — Multi-source anime engine
# ============================================================================
#  One import away from every anime source the bot supports:
#
#      from anime_sources import get_provider, download_episode
#
#  Sources (in-process): hianime.at, api.allanime.day, animegg.org,
#                         AniWave family (animewave.to/anikototv.to/animekaitv.to),
#                         GogoAnime (anitaku.pe), AnimePahe (.com),
#                         Zangetsu, TokyoInsider
#  Sources (remote):     Consumet-compatible & Aniwatch-API REST servers
#  Legacy sources:       Animetsu & AniWatch (animedl scrapers, unchanged)
# ============================================================================

import logging
import os
import re
import secrets
import shutil
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

from anime_sources.base import (  # noqa: F401
    BaseProvider, Episode, ResolvedEpisode, SearchResult, SourceError,
    Stream, get_provider, is_provider_url, provider_id_for_url,
    next_episode_url, SOURCE_CYCLE, SOURCE_NAMES,
)
from anime_sources.streamdl import download_stream  # noqa: F401

logger = logging.getLogger(__name__)


# ── Source circuit breaker (v4.20.0) ────────────────────────────────────────
# A source whose host is DNS-dead / network-dead from this server (gogo on
# Render: anitaku.to, gogoanimehd.io, gogoanime.hu all unresolvable) burns
# ~50s of retries per search — inside cross-source recovery that multiplied
# by 7 sources froze every failed download for minutes. After one hard
# network failure the source is skipped for BREAKER_TTL seconds.
import time as _time

BREAKER_TTL = 900  # 15 min
_SOURCE_BREAKER = {}  # provider_id -> reopen timestamp

_DNS_MARKERS = (
    "name or service not known", "failed to resolve", "no address associated",
    "temporary failure in name resolution", "getaddrinfo failed",
)
# TLS and transport failures need the same cooldown as DNS failures.  HTTP
# 403/404 responses are intentionally excluded: they often mean a provider is
# reachable but rejecting this server, and should remain retryable.
_TRANSPORT_MARKERS = (
    "ssl", "certificate", "connecttimeout", "connectiontimeout", "timed out",
    "connectionbroken", "connection error", "connectionerror",
    "connection refused", "remoteendclosed", "max retries exceeded",
    "network is unreachable",
)


def breaker_open(provider_id: str) -> bool:
    until = _SOURCE_BREAKER.get(provider_id)
    if not until:
        return False
    if _time.time() < until:
        return True
    _SOURCE_BREAKER.pop(provider_id, None)
    return False


def breaker_trip(provider_id: str, ttl: int = BREAKER_TTL) -> None:
    _SOURCE_BREAKER[provider_id] = _time.time() + ttl
    logger.warning("%s: circuit breaker OPEN — host unreachable, skipping for %ds",
                   provider_id, ttl)


def _is_network_dead(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(m in text for m in _DNS_MARKERS + _TRANSPORT_MARKERS)


def _provider_asset_url(provider, value) -> str:
    """Resolve provider-relative artwork/canonical links without losing them."""
    if isinstance(value, dict):
        value = (
            value.get("large") or value.get("medium") or value.get("url")
            or value.get("color") or ""
        )
    elif value is not None and not isinstance(value, (str, os.PathLike)):
        value = getattr(value, "url", "") or getattr(value, "large", "") or ""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.startswith("//"):
        return "https:" + raw
    try:
        if urlsplit(raw).scheme:
            return raw
    except (TypeError, ValueError):
        return raw
    base = (
        getattr(provider, "SITE", "") or getattr(provider, "BASE", "")
        or getattr(provider, "base_url", "")
    )
    if not base:
        module = sys.modules.get(provider.__class__.__module__)
        base = (
            getattr(module, "SITE", "") if module else ""
        ) or (getattr(module, "BASE", "") if module else "")
    return urljoin(base, raw) if base else raw


def _provider_mapping(value) -> dict:
    """Return provider result fields without requiring one concrete dataclass."""
    if isinstance(value, dict):
        return dict(value)
    try:
        if is_dataclass(value):
            return asdict(value)
    except (TypeError, ValueError):
        pass
    attributes = getattr(value, "__dict__", None)
    return dict(attributes) if isinstance(attributes, dict) else {}


def search_provider(provider_id: str, query: str, *, raise_errors: bool = False) -> list:
    """Search one provider; returns dicts shaped like the legacy scrapers'
    results so the Telegram layer needs no special casing.

    The catalog uses ``raise_errors=True`` to distinguish a provider failure
    from a successful empty search.  Existing recovery/callers retain the
    original best-effort ``[]`` behavior.
    """
    already_open = breaker_open(provider_id)
    if already_open:
        logger.info("%s: breaker open — search skipped", provider_id)
        if raise_errors:
            raise SourceError(f"{provider_id}: temporarily unavailable (circuit breaker open)")
        return []
    try:
        provider = get_provider(provider_id)
        if hasattr(provider, "enabled") and not provider.enabled:
            return []
        rows = []
        for result in provider.search(query):
            if isinstance(result, dict):
                # A few remote adapters return dictionaries instead of the
                # SearchResult dataclass.  Accept both without discarding the
                # artwork and canonical link supplied by those APIs.
                result_id = result.get("id", "")
                title = result.get("title") or result_id
                kind = result.get("type") or ""
                cover = (
                    result.get("cover") or result.get("poster")
                    or result.get("thumbnail") or result.get("image")
                    or result.get("cover_url") or result.get("thumb")
                    or result.get("coverImage") or ""
                )
                canonical = (
                    result.get("url") or result.get("canonical")
                    or result.get("canonical_url") or result.get("link") or ""
                )
            else:
                result_id = getattr(result, "id", "")
                title = getattr(result, "title", "") or result_id
                kind = getattr(result, "type", "") or ""
                cover = (
                    getattr(result, "cover", "")
                    or getattr(result, "poster", "")
                    or getattr(result, "thumbnail", "")
                    or getattr(result, "image", "")
                    or getattr(result, "cover_url", "")
                    or getattr(result, "thumb", "")
                    or getattr(result, "coverImage", "")
                    or ""
                )
                canonical = (
                    getattr(result, "url", "") or getattr(result, "canonical", "")
                    or getattr(result, "canonical_url", "") or getattr(result, "link", "")
                    or ""
                )
            cover = _provider_asset_url(provider, cover)
            canonical = _provider_asset_url(provider, canonical)
            if not result_id or not title:
                continue
            rows.append({
                "title": title,
                # namespaced ids flow through the existing callback chain
                "id": f"{provider_id}:{result_id}",
                "type": f"{provider.name} · {kind}" if kind else provider.name,
                "provider": provider_id,
                "cover": str(cover or ""),
                "url": str(canonical or ""),
            })
        return rows
    except Exception as e:
        logger.warning("search on %s failed: %s", provider_id, e)
        if _is_network_dead(e) and not already_open:
            breaker_trip(provider_id)
        if raise_errors:
            raise
        return []


def _episode_entries(provider, entries) -> list:
    """Normalize provider Episode objects and remote API dictionaries."""
    rows = []
    for ep in entries or []:
        if isinstance(ep, dict):
            number = ep.get("number") or ep.get("num") or ep.get("ep_number") or ""
            rows.append({
                "title": ep.get("title") or f"Episode {number}",
                "number": str(number),
                "url": ep.get("url") or ep.get("id") or "",
                "type": ep.get("type") or provider.name,
                **({"thumbnail": ep.get("thumbnail") or ep.get("cover")}
                   if ep.get("thumbnail") or ep.get("cover") else {}),
            })
            continue
        number = getattr(ep, "number", "") or getattr(ep, "num", "")
        row = {
            "title": getattr(ep, "title", "") or f"Episode {number}",
            "number": str(number),
            "url": getattr(ep, "url", "") or "",
            "type": provider.name,
        }
        thumbnail = (
            getattr(ep, "thumbnail", "") or getattr(ep, "cover", "")
            or getattr(ep, "image", "")
        )
        if thumbnail:
            row["thumbnail"] = thumbnail
        rows.append(row)
    return rows


def list_provider_episodes(provider_id: str, anime_id: str) -> list:
    """List episodes for a provider anime; returns legacy entry dicts
    ({'title', 'number', 'url', 'type'})."""
    provider = get_provider(provider_id)
    return _episode_entries(provider, provider.episodes(anime_id))


def get_provider_details(provider_id: str, anime_id: str, *, title: str = "",
                         cover: str = "", url: str = "") -> dict:
    """Return series metadata and episodes without imposing a catalog route.

    Newer adapters can implement ``get_series``/``details`` and return the
    same cover/description fields used by Manhua-Bot.  Older adapters only
    implement ``episodes``; the fallback keeps those downloads working while
    retaining the search result's title and artwork.
    """
    provider = get_provider(provider_id)
    info = {}
    for method_name in ("get_series", "details", "series"):
        method = getattr(provider, method_name, None)
        if not callable(method):
            continue
        try:
            candidate = method(anime_id)
        except Exception:
            # A details endpoint is optional enrichment.  The episode API is
            # still useful when a site does not expose a series endpoint.
            continue
        if isinstance(candidate, dict):
            info = dict(candidate)
            break
        candidate_info = _provider_mapping(candidate)
        if candidate_info or candidate:
            info = candidate_info or {
                "title": getattr(candidate, "title", "") or title,
                "cover": getattr(candidate, "cover", "") or cover,
                "url": getattr(candidate, "url", "") or url,
            }
            break
    if info:
        cover_value = (
            info.get("cover") or info.get("poster") or info.get("image")
            or info.get("coverImage") or ""
        )
        info["cover"] = _provider_asset_url(provider, cover_value)
        canonical_value = (
            info.get("url") or info.get("canonical") or info.get("canonical_url")
            or info.get("link") or ""
        )
        info["url"] = _provider_asset_url(provider, canonical_value)
    raw_episodes = info.get("episodes")
    if raw_episodes:
        # ``get_series`` implementations may return Episode dataclasses just
        # like ``episodes()``.  Normalize both paths before Telegram sees them.
        info["episodes"] = _episode_entries(provider, raw_episodes)
    else:
        try:
            info["episodes"] = _episode_entries(provider, provider.episodes(anime_id))
        except Exception:
            info["episodes"] = []
    if not info.get("title") or (title and info.get("title") == anime_id):
        # Some release APIs omit the series title.  Don't replace the useful
        # search title with a raw provider session/slug in that case.
        info["title"] = title or info.get("title") or anime_id
    if not info.get("cover"):
        info["cover"] = _provider_asset_url(
            provider, cover or info.get("poster") or info.get("image") or ""
        )
    if not info.get("url"):
        info["url"] = _provider_asset_url(provider, url or "")
    info.setdefault("provider", provider_id)
    return info


# recovery miss-cache (v4.20.2): one user tap ran recovery up to 6×
# (2 resolve tries × 3 retry attempts); each miss costs ~15-40s of searches.
_RECOVERY_MISS_TTL = 180
_RECOVERY_MISS = {}   # url -> last-miss timestamp


def _cross_source_recover(url, progress_queue, name_hint=None):
    """Last-resort: a legacy/dead-source episode URL is re-resolved on LIVE
    sources by show-slug + episode number. Returns (provider, resolved) or
    None. This is what makes 'just send the link' work even when the site
    the link points at is gone.

    name_hint: the human show title the UI already knows (v4.19.1). The
    source's own show-name API may be rate-limited exactly when its streams
    are — the hint lets recovery proceed anyway."""
    import logging as _log
    from anime_sources.base import SourceError as _SE
    u = (url or "").lower()
    legacy = any(k in u for k in ("animetsu", "aniwatch", "animepahe.si/"))
    m_slug = re.search(r"/(?:anime|watch)/([a-z0-9-]+)", u)
    m_id = re.match(r"([a-z]+)://([^/]+)/([^/?#]+)", u)   # e.g. allanime://<showid>/<ep>
    if not m_slug and m_id:
        # ID-only URL: ask the source provider for the show NAME, then
        # recover the same episode on the live sources by name + number
        try:
            # collect every name the source knows + the UI's title — the
            # romaji can be an unsearchable short form ('1P') while the
            # english variant finds the show elsewhere (v4.20.0)
            name_candidates = []
            try:
                src_prov = get_provider(m_id.group(1))
                if hasattr(src_prov, "show_name_variants"):
                    name_candidates = [
                        v for v in (src_prov.show_name_variants(m_id.group(2)) or []) if v]
                else:
                    _n = getattr(src_prov, "show_name", lambda _sid: "")(m_id.group(2)) or ""
                    name_candidates = [_n] if _n else []
            except Exception:
                name_candidates = []
            if name_hint and name_hint not in name_candidates:
                name_candidates.append(name_hint)
            if not name_candidates:
                return None
            ep_num = m_id.group(3)
            if "?" in ep_num:  # schemes that carry query data (aniwave ids=…)
                ep_num = ep_num.split("?", 1)[0]
            _log.getLogger(__name__).info(
                "recovery(id): names=%s ep=%s", name_candidates, ep_num)
            progress_queue.put({"status": f"🔁 ꜱᴏᴜʀᴄᴇ ꜰᴀɪʟᴇᴅ — ꜰɪɴᴅɪɴɢ '{name_candidates[0]}' ᴇᴘ {ep_num} ᴇʟꜱᴇᴡʜᴇʀᴇ…"})
            from anime_sources.base import cached_streams as _cs2
            for name in name_candidates:
                words = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]
                for src in ("hianime", "animegg", "aniwave", "aniworld", "animeworldind", "zangetsu", "gogo"):
                    try:
                        results = search_provider(src, name)
                    except Exception as _se:
                        _log.getLogger(__name__).info(
                            "recovery(id): %s search failed: %s", src, _se)
                        continue
                    if not results:
                        _log.getLogger(__name__).info(
                            "recovery(id): %s '%s' → 0 results", src, name)
                        continue
                    def _score(r, words=words):
                        rid = str(r.get("id", "")).lower()
                        return sum(1 for w in words if w in rid)
                    best = max(results, key=_score)
                    if _score(best) == 0:
                        _log.getLogger(__name__).info(
                            "recovery(id): %s '%s' → no title match in %d results",
                            src, name, len(results))
                        continue
                    prov = get_provider(src)
                    anime_id = best["id"].split(":", 1)[-1]
                    try:
                        eps = prov.episodes(anime_id)
                    except Exception as _ee:
                        _log.getLogger(__name__).info(
                            "recovery(id): %s episodes failed: %s", src, _ee)
                        continue
                    ep = next((e for e in eps if str(e.number) == str(ep_num)), None)
                    if ep is None:
                        _log.getLogger(__name__).info(
                            "recovery(id): %s has %d eps, #%s missing", src, len(eps), ep_num)
                        continue
                    try:
                        resolved = _cs2(f"res:{src}:{ep.url}", prov.resolve, ep.url)
                    except Exception as _re:
                        # per-source isolation: one embed crash must not abort the rest
                        _log.getLogger(__name__).info(
                            "recovery(id): %s resolve failed: %s", src, _re)
                        continue
                    if resolved and getattr(resolved, "streams", []):
                        progress_queue.put({"status": f"✅ ꜰᴏᴜɴᴅ ᴏɴ {prov.name} — ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ…"})
                        return prov, resolved
        except Exception as e:
            logging.getLogger(__name__).info("ID-recovery failed: %s", e)
        logging.getLogger(__name__).info(
            "recovery(id): exhausted — no source served this episode")
        return None
    if not m_slug:
        if legacy:
            return None
        m_slug = re.search(r"'([^']*)' ep", u)
        if not m_slug:
            return None
    slug = m_slug.group(1)
    m_ep = re.search(r"episode[_-](\d+)", u) or re.search(r"[?&]ep=([^&/]+)", u)
    ep_num = m_ep.group(1) if m_ep else None
    # "show-name-123" style slugs: trailing number is usually not the ep
    words = [w for w in slug.split("-") if not w.isdigit()]
    query = " ".join(words[:5])
    _log.getLogger(__name__).info(
        "cross-source recovery: '%s' ep=%s from %s", query, ep_num, u[:60])
    progress_queue.put({"status": f"🔁 ꜱᴏᴜʀᴄᴇ ꜰᴀɪʟᴇᴅ — ꜰɪɴᴅɪɴɢ '{query}' ᴏɴ ᴀɴᴏᴛʜᴇʀ ꜱᴏᴜʀᴄᴇ…"})
    from anime_sources.base import cached_streams as _cs
    for src in ("hianime", "allanime", "animegg", "aniwave", "aniworld", "animeworldind", "zangetsu", "gogo"):
        try:
            results = search_provider(src, query)
            if not results:
                _log.getLogger(__name__).info("recovery: %s → 0 results", src)
                continue
            # best title match on the slug words
            def _score(r):
                rid = str(r.get("id", "")).lower()
                return sum(1 for w in words if w in rid)
            best = max(results, key=_score)
            if _score(best) == 0:
                _log.getLogger(__name__).info(
                    "recovery: %s → no title match in %d results", src, len(results))
                continue
            prov = get_provider(src)
            anime_id = best["id"].split(":", 1)[-1]
            eps = prov.episodes(anime_id)
            ep = None
            if ep_num:
                for e in eps:
                    if str(e.number) == str(ep_num):
                        ep = e
                        break
            # Never silently download episode 1 when the requested episode
            # is absent; that produces a plausible but wrong file.
            if ep is None and eps and not ep_num:
                ep = eps[0]
            if ep is None:
                continue
            try:
                resolved = _cs(f"res:{src}:{ep.url}", prov.resolve, ep.url)
            except Exception as _re:
                _log.getLogger(__name__).info(
                    "recovery: %s resolve failed: %s", src, _re)
                continue
            if resolved and getattr(resolved, "streams", []):
                _log.getLogger(__name__).info(
                    "cross-source recovery: served by %s", src)
                progress_queue.put({"status": f"✅ ꜰᴏᴜɴᴅ ᴏɴ {prov.name} — ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ…"})
                return prov, resolved
        except Exception as e:
            _log.getLogger(__name__).info("recovery via %s failed: %s", src, e)
    return None


def _url_episode_number(url: str) -> str | None:
    """Best-effort episode number for preferred-provider recovery."""
    value = str(url or "")
    patterns = (
        r"[?&]ep=([^&#]+)",
        r"/episode/([^/?#]+)",
        r"episode[_-](\d+(?:\.\d+)?)",
        r"://[^/]+/([^/?#]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, value, re.I)
        if match:
            return match.group(1)
    return None


def _same_episode(left, right) -> bool:
    if left is not None and right is not None and str(left) == str(right):
        return True
    try:
        return float(left) == float(right)
    except (TypeError, ValueError):
        return False


def _title_hint_from_url(url: str) -> str:
    """Recover a searchable show name when a pasted link has only EP metadata."""
    value = str(url or "")
    match = re.match(r"([a-z]+)://([^/]+)/", value, re.I)
    scheme_provider = match.group(1).lower() if match else ""
    scheme_series_id = match.group(2) if match else ""
    if match:
        try:
            original = get_provider(scheme_provider)
            series_id = match.group(2)
            variants = getattr(original, "show_name_variants", None)
            if callable(variants):
                names = variants(series_id) or []
            else:
                show_name = getattr(original, "show_name", None)
                names = [show_name(series_id)] if callable(show_name) else []
            if isinstance(names, str):
                names = [names]
            name = next((str(item).strip() for item in names if str(item).strip()), "")
            if name:
                return name
        except Exception:
            pass
    if value.startswith("catalog://"):
        from urllib.parse import unquote
        raw = value[len("catalog://"):].split("/", 1)[0]
        value = unquote(raw).split(":", 1)[-1]
    else:
        slug_match = re.search(r"/(?:anime|watch)/([a-z0-9-]+)", value, re.I)
        if slug_match:
            value = slug_match.group(1)
        elif scheme_series_id and scheme_provider in {
                "hianime", "zangetsu", "gogo", "aniwave", "animeworldind",
                "animegg", "tokyoinsider"}:
            value = scheme_series_id
        else:
            return ""
    words = [
        word for word in re.split(r"[-_]+", value.lower())
        if word and not word.isdigit()
    ]
    return " ".join(words[:5])


def _preferred_provider_resolve(url: str, source: str, name_hint: str | None,
                                episode_number, progress_queue):
    """Resolve a named episode on one explicitly selected provider.

    This is intentionally conservative: a title search alone is not enough to
    select an episode.  The caller supplies the episode number from its session,
    and a missing/ambiguous match returns ``None`` so normal recovery can run.
    """
    if not source or source == "all" or episode_number in (None, ""):
        return None
    name_hint = str(name_hint or "").strip()
    if not name_hint or re.fullmatch(
            r"\s*episode\s+\d+(?:\.\d+)?\s*", name_hint, re.I):
        name_hint = _title_hint_from_url(url)
    if not name_hint:
        return None
    try:
        provider = get_provider(source)
        results = search_provider(source, str(name_hint))
        if not results:
            return None
        query = re.sub(r"[^a-z0-9]+", " ", str(name_hint).lower()).strip()
        words = [word for word in query.split() if len(word) > 1]

        def score(row):
            title = re.sub(r"[^a-z0-9]+", " ", str(row.get("title") or "").lower())
            identifier = re.sub(r"[^a-z0-9]+", " ", str(row.get("id") or "").lower())
            if title == query:
                return 10000
            return sum(1 for word in words if word in title or word in identifier)

        best = max(results, key=score)
        if score(best) <= 0:
            return None
        anime_id = str(best.get("id") or "")
        if anime_id.startswith(f"{source}:"):
            anime_id = anime_id.split(":", 1)[1]
        if not anime_id:
            return None
        episodes = provider.episodes(anime_id) or []
        episode = None
        for item in episodes:
            number = (item.get("number") or item.get("ep_number")) \
                if isinstance(item, dict) else getattr(item, "number", "")
            if _same_episode(number, episode_number):
                episode = item
                break
        if episode is None:
            return None
        episode_url = (episode.get("url") if isinstance(episode, dict)
                       else getattr(episode, "url", ""))
        if not episode_url:
            return None
        from anime_sources.base import cached_streams
        resolved = cached_streams(
            f"res:{source}:{episode_url}", provider.resolve, episode_url,
        )
        if not resolved or not getattr(resolved, "streams", []):
            return None
        progress_queue.put({
            "status": f"🌐 Using selected source: {getattr(provider, 'name', source)}"
        })
        return provider, resolved
    except Exception as exc:
        logger.info("preferred source %s could not resolve %s: %s", source, url, exc)
        return None


# A gate/player page can list a short promo or intro clip before the episode.
# Anything shorter than this is not an episode: it is rejected and the next
# candidate is tried.  An unknown duration is accepted (fail-open).
MIN_EPISODE_SECONDS = 60


def _probe_duration(path) -> int:
    """Best-effort duration in whole seconds; 0 when it cannot be read."""
    try:
        from animedl.core.images import probe_video
        return int(probe_video(str(path)).get("duration") or 0)
    except Exception:  # noqa: BLE001 - probing must never fail a download
        return 0


def download_provider_episode(url: str, download_path: Path, progress_queue,
                              quality: str = "auto", name_override: str = None,
                              season_override: str = None,
                              ep_num_override: str = None,
                              title_fallback: str = None,
                              ep_num_fallback: str = None,
                              preferred_source: str = None,
                              audio_preference: str = None,
                              subtitle_urls: list = None) -> bool:
    """Resolve + download one episode from any provider, emitting the
    progress-queue contract used by animedl's upload pipeline.

    Returns True when at least one file was handed to the queue.
    """
    try:
        provider_id = provider_id_for_url(url)
        provider = get_provider(provider_id)
    except Exception:
        # unknown/dead-source URL → skip straight to cross-source recovery
        provider_id, provider = None, None

    # Retry the resolve step once — embed/server pages fail transiently
    # (Cloudflare interstitials, AJAX blips), and a batch/auto run should
    # not lose an episode to a one-off hiccup.
    resolved = None
    resolve_failures = []
    selected_source = str(preferred_source or "").strip()
    if selected_source and selected_source != "all":
        try:
            original_source = provider_id_for_url(url)
        except Exception:
            original_source = None
        if selected_source != original_source:
            episode_number = ep_num_override or ep_num_fallback or _url_episode_number(url)
            recovered = _preferred_provider_resolve(
                url, selected_source, name_override or title_fallback,
                episode_number, progress_queue,
            )
            if recovered is not None:
                provider, resolved = recovered
                provider_id = getattr(provider, "id", selected_source)
    if provider is not None and breaker_open(provider_id):
        resolve_failures.append(f"{provider_id}: temporarily unavailable (circuit breaker open)")
    from anime_sources.base import SourceError as _SE, cached_streams as _cs
    for _attempt in range(2 if provider is not None and resolved is None and not breaker_open(provider_id) else 0):
        try:
            # cache-hit when the quality menu prefetched this episode already
            from anime_sources.media import _key_guard as _guard
            with _guard(f"res:{provider_id}:{url}"):
                resolved = _cs(f"res:{provider_id}:{url}", provider.resolve, url)
            break
        except Exception as e:
            resolve_failures.append(f"{type(e).__name__}: {e}")
            if _is_network_dead(e):
                breaker_trip(provider_id)
            # PROD FIX (v4.19.0): this used to catch only (_SE, RequestException),
            # so any resolver bug — e.g. AllAnime returning a JSON string and the
            # code calling .get on it — escaped as the cryptic
            # "Download error on attempt N: 'str' object has no attribute 'get'"
            # instead of falling through to retry + cross-source recovery.
            if _attempt or breaker_open(provider_id):
                break  # fall into cross-source recovery, then the guard raises
            logging.getLogger(__name__).info(
                "resolve failed for %s (%s: %s) — retrying once", url, type(e).__name__, e
            )
            import time as _t
            _t.sleep(1.5)

    # ── DUB FALLBACK (v4.20.0): some shows publish links for one audio
    # track only (allanime '1P' EP19 served 0 sub sourceUrls). Retry the
    # SAME provider in the other mode before abandoning the source. ──
    if (provider is not None and not breaker_open(provider_id)
            and (resolved is None or not getattr(resolved, "streams", []))):
        try:
            resolved_dub = _cs(f"res:{provider_id}:{url}:dub", provider.resolve, url, "dub")
            if resolved_dub and getattr(resolved_dub, "streams", []):
                progress_queue.put({"status": "🔁 ꜱᴜʙ ʟɪɴᴋꜱ ᴇᴍᴘᴛʏ — ᴜꜱɪɴɢ ᴅᴜʙ ᴀᴜᴅɪᴏ…"})
                resolved = resolved_dub
        except Exception as e:
            resolve_failures.append(f"{type(e).__name__}: {e}")
            if _is_network_dead(e):
                breaker_trip(provider_id)

    # ── CROSS-SOURCE RECOVERY ──
    # Legacy flows (default source was the DNS-dead animetsu / the rotated
    # aniwatchtv) hand us URLs the engine can't resolve. Instead of dying,
    # recover: search LIVE sources with the show slug from the URL, match
    # the episode number, and download from whichever source serves it.
    if resolved is None or not getattr(resolved, "streams", []):
        import time as _tm
        _miss_at = _RECOVERY_MISS.get(url)
        if _miss_at and _tm.time() - _miss_at < _RECOVERY_MISS_TTL:
            logging.getLogger(__name__).info(
                "recovery: skipped — missed for this url %ds ago", int(_tm.time() - _miss_at))
        else:
            recovered = _cross_source_recover(
                url, progress_queue, name_hint=(name_override or title_fallback))
            if recovered is not None:
                _RECOVERY_MISS.pop(url, None)
                provider, provider_id, resolved = recovered[0], recovered[0].id, recovered[1]
            else:
                _RECOVERY_MISS[url] = _tm.time()
    if resolved is None or not getattr(resolved, "streams", []):
        detail = resolve_failures[-1] if resolve_failures else "no stream on any source"
        raise _SE(f"resolve failed for {url}: {detail}")

    # ── STREAM SHAPE NORMALIZATION (PROD FIX v4.19.0) ──
    # Resolvers return dicts, Stream dataclasses (zangetsu/kaiwave/tokyoinsider),
    # or — from a bad response — bare url strings. The downloader speaks ONE
    # shape (dicts); without this, pick() crashed with
    # "'str' object has no attribute 'get'" / "'Stream' object has no …".
    _norm_streams = []
    for s in (getattr(resolved, "streams", None) or []):
        if isinstance(s, str):
            if s.startswith("http"):
                _norm_streams.append({"quality": "auto", "url": s})
        elif isinstance(s, dict):
            if s.get("url"):
                _norm_streams.append(s)
        else:
            u = getattr(s, "url", "")
            if u:
                _norm_streams.append({
                    "quality": getattr(s, "quality", "auto") or "auto",
                    "url": u,
                    "audio": getattr(s, "audio", "sub") or "sub",
                    "headers": getattr(s, "headers", {}) or {},
                })
            # lift per-stream subtitles (kaiwave/zangetsu carry them on Stream)
            st_subs = getattr(s, "subtitles", None)
            if st_subs and not getattr(resolved, "subtitles", None):
                resolved.subtitles = [st_subs] if isinstance(st_subs, str) else list(st_subs)
    resolved.streams = _norm_streams
    if _norm_streams and not (getattr(resolved, "subtitles", None) or []):
        for n in _norm_streams:
            st_subs = n.get("subtitles")
            if st_subs:
                resolved.subtitles = [st_subs] if isinstance(st_subs, str) else list(st_subs)
                break

    # ── USER MEDIA CHOICES (explicit; None keeps the previous behaviour) ──
    # Work on a copy: ``resolved`` may be the shared stream-cache object, and
    # a per-user audio choice must not leak into later downloads.
    if audio_preference:
        from anime_sources.media import filter_streams_by_audio, audio_label
        kept, matched = filter_streams_by_audio(resolved.streams, audio_preference)
        if not matched:
            progress_queue.put({
                "error": f"{audio_label(audio_preference)} audio is not offered for this episode."
            })
            return False
        import copy as _copy
        resolved = _copy.copy(resolved)
        resolved.streams = kept

    # An explicit media choice (audio or subtitles) is strict: the file must
    # match what the user chose, so nothing below may substitute silently.
    strict_choice = audio_preference is not None or subtitle_urls is not None
    if subtitle_urls:
        from anime_sources.media import select_subtitle_urls as _select_subs
        _offered = _select_subs(list(getattr(resolved, "subtitles", []) or []), subtitle_urls)
        if len(_offered) != len(set(subtitle_urls)):
            progress_queue.put({
                "error": "The selected subtitle track is no longer offered by this source. "
                         "Choose subtitles again or pick 'No subtitles'."
            })
            return False

    title = name_override or resolved.title or title_fallback or "Anime"
    ep_num = str(ep_num_override or resolved.ep_num or ep_num_fallback or "1")
    season = str(season_override or resolved.season or "1")

    def sanitize(name: str) -> str:
        return re.sub(r'[\\/*?:"<>|]', "", name)

    def quality_number(value):
        """Canonicalize 720/720p (and 4K/2160) for selector decisions."""
        label = str(value or "").strip().lower()
        if label in ("4k", "uhd"):
            return "2160"
        match = re.fullmatch(r"(\d{3,4})p?", label)
        return match.group(1) if match else None

    def pick(streams, wanted: str):
        # strict on a numeric want: the explicit fallback below reports the
        # substitution to the user (silent best-guess hid quality surprises)
        wanted_number = quality_number(wanted)
        if wanted_number:
            for s in streams:
                if quality_number(s.get("quality")) == wanted_number:
                    return s
            return None
        return streams[0] if streams else None

    # any numeric quality (480 included) labels the file as itself; only a
    # genuinely non-numeric request falls back to "auto"
    wanted_quality = str(quality) if quality not in (None, "") else "auto"
    requested_number = quality_number(wanted_quality)
    if requested_number:
        wanted_quality = requested_number
    qual_str = wanted_quality if wanted_quality.isdigit() else "auto"
    # A unique directory per run: two runs of one episode/quality used to share
    # it, and the engine's "files created during this run" lookup could then
    # pick up the other run's output.  Removed again after success or failure.
    download_path = Path(download_path).absolute()
    task_dir = download_path / (
        f"{provider_id}_{sanitize(title)[:40]}_{ep_num}_{qual_str}_{secrets.token_hex(4)}")
    task_dir.mkdir(parents=True, exist_ok=True)

    from config import FORMAT as _F  # re-read inside thread-safe scope
    if audio_preference in (None, ""):
        audio_tag = "JP"            # legacy route: unchanged filename
    elif str(audio_preference).lower() == "sub":
        audio_tag = "SUB"
    elif str(audio_preference).lower() == "dub":
        audio_tag = "DUB"
    else:
        audio_tag = re.sub(r"[^A-Za-z0-9]+", "", str(audio_preference))[:12].upper() or "JP"
    base_name = sanitize(_F.format(
        season=season, episode=ep_num, title=title,
        quality=f"{qual_str}p", audio=audio_tag,
    ))

    stream = pick(resolved.streams, wanted_quality if wanted_quality.isdigit() else "")
    if not stream and wanted_quality.isdigit() and resolved.streams and not strict_choice:
        # quality fallback: requested variant missing → nearest available
        stream = resolved.streams[0]
        progress_queue.put({"status": f"ℹ️ {qual_str}ᴘ ɴᴏᴛ ᴀᴠᴀɪʟᴀʙʟᴇ — ᴜꜱɪɴɢ {stream.get('quality', 'auto')}"})
    if not stream:
        if strict_choice and wanted_quality.isdigit():
            progress_queue.put({"error": f"{qual_str}p is not offered for this episode with the chosen audio."})
        else:
            progress_queue.put({"error": "No stream available on this source."})
        return False

    # A resolved playlist can contain several variants.  If one CDN/embed
    # fails, try the other variants before declaring the whole source dead.
    # Keep the attempt count bounded; each downloader already has its own
    # segment/network retries.
    candidates = [stream] + [item for item in resolved.streams if item is not stream]
    if strict_choice and wanted_quality.isdigit():
        # Retry other CDN variants of the SAME quality only; never another height.
        candidates = [item for item in candidates
                      if quality_number(item.get("quality")) == wanted_quality]
    candidates = candidates[:3]
    save_name = f"{base_name}_{provider_id}"
    last_error = None
    errors = []
    for attempt, candidate in enumerate(candidates):
        if attempt:
            progress_queue.put({
                "status": f"ℹ️ ꜱᴛʀᴇᴀᴍ ꜰᴀɪʟᴇᴅ — ᴛʀʏɪɴɢ ᴀɴᴏᴛʜᴇʀ ꜱᴏᴜʀᴄᴇ ꜱᴛʀᴇᴀᴍ…"
            })
        try:
            final_path = download_stream(
                stream_url=candidate["url"],
                headers=candidate.get("headers") or {},
                task_dir=task_dir,
                save_name=save_name,
                title=f"{title} [EP {ep_num}]",
                progress_queue=progress_queue,
                quality=(
                    quality_number(candidate.get("quality"))
                    or (
                        wanted_quality
                        if wanted_quality.isdigit()
                        and str(candidate.get("quality") or "auto") == "auto"
                        else str(candidate.get("quality") or wanted_quality)
                    )
                ),
            )

            # A short clip is an ad or intro, not the episode: never deliver it.
            seconds = _probe_duration(final_path)
            if 0 < seconds < MIN_EPISODE_SECONDS:
                Path(final_path).unlink(missing_ok=True)
                raise RuntimeError(
                    f"short clip ({seconds} s), likely an ad or intro, not the episode")

            # rename to the canonical format name (keep extension)
            final_file = download_path / f"{base_name}{Path(final_path).suffix}"
            try:
                os.replace(final_path, final_file)
            except Exception:
                final_file = Path(final_path)

            # Subtitle embedding (hianime/aniwave/zangetsu resolvers ship .vtt
            # tracks — mux them in, stream-copy) — before chapters so the
            # chapter remux carries the sub streams too. Strictly fail-open.
            from anime_sources.media import subtitle_pairs
            _pairs = subtitle_pairs(getattr(resolved, "subtitles", None) or [], subtitle_urls)
            _subs = [url for url, _ in _pairs]
            if _subs:
                embedded = False
                try:
                    from anime_sources.subtitles import embed_subtitles
                    embedded = bool(embed_subtitles(
                        str(final_file), _subs, labels=[label for _, label in _pairs]))
                except Exception as exc:
                    logging.getLogger(__name__).info("subtitle embedding failed: %s", exc)
                if embedded:
                    progress_queue.put({"status": "ℹ️ ꜱᴜʙᴛɪᴛʟᴇꜱ ᴇᴍʙᴇᴅᴅᴇᴅ"})
                elif subtitle_urls:
                    # The user asked for subtitles; say plainly they are missing.
                    progress_queue.put({"status": "⚠️ ꜱᴜʙᴛɪᴛʟᴇꜱ ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴇᴍʙᴇᴅᴅᴇᴅ — ꜱᴀᴠɪɴɢ ᴡɪᴛʜᴏᴜᴛ ᴛʜᴇᴍ"})

            # AniSkip chapters (OP/ED markers for players) — strictly fail-open
            try:
                from anime_sources.aniskip import maybe_add_chapters
                if maybe_add_chapters(str(final_file), title, ep_num):
                    progress_queue.put({"status": "ℹ️ ᴏᴘ/ᴇᴅ ᴄʜᴀᴘᴛᴇʀꜱ ᴀᴅᴅᴇᴅ (ᴀɴɪꜱᴋɪᴘ)"})
            except Exception:
                pass

            if Path(final_file).parent != task_dir:
                shutil.rmtree(task_dir, ignore_errors=True)
            progress_queue.put({
                "finished": True,
                "filename": str(final_file),
                "title": f"{base_name}",
            })
            return True
        except Exception as e:
            last_error = e
            errors.append(f"{candidate.get('quality', 'auto')}: {e}")
            logging.getLogger(__name__).info(
                "download failed for %s (%s), trying another stream: %s",
                provider_id, candidate.get("quality", "auto"), e,
            )
            # Retrying cannot fix a full disk and would only duplicate the
            # user-facing error.  Other failures are safe to recover from.
            if "disk space" in str(e).lower():
                break

    shutil.rmtree(task_dir, ignore_errors=True)
    detail = " | ".join(errors) or str(last_error or "download failed")
    progress_queue.put({
        "error": f"{provider.name}: {detail[:1200]} — try another quality/source or retry in a minute."
    })
    return False
