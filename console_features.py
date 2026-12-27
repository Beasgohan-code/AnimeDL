"""Guarded source-health and link-metadata features for the web console.

The dashboard deliberately keeps network work out of the request event loop.
This module exposes small, synchronous collectors which ``console_api`` runs in
worker threads.  No scraper or upstream response is rendered as HTML: metadata
is normalised to text and URLs before it reaches the browser.
"""
from __future__ import annotations

import asyncio
import html as html_lib
import json
import logging
import re
import socket
import threading
import time
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Any, Iterable
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

MAX_HTML_BYTES = 512 * 1024
MAX_FIELD = 1200
MAX_LINKS = 24
HEALTH_COOLDOWN = 1800
USER_AGENT = "AnimeDL-Console/1.0 (+link-metadata-preview)"


class LinkPreviewError(ValueError):
    """A safe, user-actionable link preview error."""


def _clean(value: Any, limit: int = MAX_FIELD) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    value = html_lib.unescape(value)
    value = re.sub(r"<[^>]*>", " ", value)
    return " ".join(value.split())[:limit]


def _plain_label(value: Any) -> str:
    # Legacy provider names often contain a leading emoji.  Keep the label
    # readable in the web UI without relying on a particular emoji font.
    return re.sub(r"^[^\w]+", "", _clean(value, 100)).strip() or "Source"


def _host(value: str) -> str:
    try:
        return urlsplit(value).hostname or ""
    except Exception:
        return ""


def _cooldown(last_failure: float) -> int:
    if not last_failure:
        return 0
    return max(0, int(HEALTH_COOLDOWN - (time.time() - last_failure)))


def build_source_inventory(labels: dict | None = None) -> list[dict[str, Any]]:
    """Return every registered source, including sources not in the legacy cycle.

    The catalog is the source of truth for the large registry.  The legacy
    provider names are merged in as well so a dashboard never silently hides a
    source merely because it uses a different adapter.
    """
    labels = labels or {}
    raw_rows: list[dict[str, Any]] = []
    # ``labels`` is display metadata, not a second registry.  In particular,
    # anikoto/animesalt are aliases for the legacy animetsu/aniwatch slots and
    # must not be counted as additional configured sources.
    sites: dict[str, Any] = {}
    anime_sites_module = None
    try:
        from animedl.scraper import anime_sites, catalog
        anime_sites_module = anime_sites
        sites = anime_sites.SITES
        raw_rows.extend(catalog.source_rows(include_adult=True))
    except Exception as exc:  # dashboard remains useful during a partial boot
        logger.debug("catalog inventory unavailable: %s", exc)
        try:
            from animedl.scraper import anime_sites
            sites = anime_sites.SITES
            raw_rows.extend(
                {"key": key, "name": site.name, "adult": site.adult,
                 "base_url": site.base_url}
                for key, site in sites.items()
            )
        except Exception:
            sites = {}

    # These two sources are special-cased by the catalog and may not have a
    # Site dataclass entry.
    raw_rows.extend([
        {"key": "allanime", "name": "AllAnime", "adult": False,
         "base_url": "https://allanime.day"},
        {"key": "animepahe", "name": "AnimePahe", "adult": False,
         "base_url": "https://animepahe.com"},
    ])
    try:
        from anime_sources.base import SOURCE_CYCLE, SOURCE_NAMES
        for key in SOURCE_CYCLE:
            raw_rows.append({"key": key, "name": SOURCE_NAMES.get(key, key), "base_url": ""})
        for key, name in SOURCE_NAMES.items():
            raw_rows.append({"key": key, "name": name, "base_url": ""})
    except Exception:
        pass

    # Merge duplicates while preserving the first registry order.
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for raw in raw_rows:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or raw.get("id") or "").strip()
        if not key:
            continue
        if key not in merged:
            order.append(key)
            merged[key] = dict(raw)
        else:
            for field in ("name", "base_url", "adult"):
                if not raw.get(field):
                    continue
                if not merged[key].get(field) or (
                    field == "base_url" and "://" in str(raw.get(field))
                    and "://" not in str(merged[key].get(field))
                ):
                    merged[key][field] = raw[field]

    fails_map = getattr(anime_sites_module, "_fails", {}) or {}
    down_map = getattr(anime_sites_module, "_down_at", {}) or {}
    health_state = getattr(anime_sites_module, "health_state", None)

    inventory: list[dict[str, Any]] = []
    for key in order:
        raw = merged[key]
        site = sites.get(key)
        label_tuple = labels.get(key) if isinstance(labels, dict) else None
        if isinstance(label_tuple, (tuple, list)):
            label = label_tuple[0] if label_tuple else _plain_label(raw.get("name") or key)
            label_host = label_tuple[1] if len(label_tuple) > 1 else ""
        else:
            label = label_tuple or _plain_label(raw.get("name") or key)
            label_host = ""
        host = label_host or _host(str(raw.get("base_url") or ""))
        fails = int(fails_map.get(key, 0) or 0)
        last_failure = float(down_map.get(key, 0) or 0)
        state = "unknown"
        registry_state = "unknown"
        if health_state is not None:
            try:
                registry_state = health_state(key)
                # With no failure history the registry's default is "good",
                # but that is not evidence of a live probe.  Keep the public
                # state unknown until the console actually checks it.
                if fails or last_failure:
                    state = registry_state
            except Exception:
                state = "down" if fails >= 2 else "shaky"
                registry_state = state
        adult = bool(raw.get("adult") or (site and site.adult))
        if adult:
            state = "restricted"
            registry_state = "restricted"
        enabled = bool(raw.get("enabled", not raw.get("disabled", False)))
        if site is not None:
            enabled = bool(getattr(site, "enabled", True))
        disabled_reason = str(raw.get("disabled_reason") or (getattr(site, "disabled_reason", "") if site is not None else "") or "")
        provider_keys = {"hianime", "allanime", "gogo", "zangetsu", "tokyoinsider",
                         "animepahe", "aniwave", "aniworld", "animeworldind", "animegg",
                         "consumet", "aniwatchapi"}
        # Several names occur in both registries.  The provider used by the
        # downloader must win for health checks; otherwise a dashboard could
        # report a different scraper as healthy while downloads still fail.
        if key in ("animetsu", "aniwatch"):
            engine = "legacy"
        elif key in provider_keys:
            engine = "provider"
        else:
            engine = "catalog" if key in sites else "legacy"
        if key in ("consumet", "aniwatchapi"):
            engine = "remote"
        inventory.append({
            "id": key,
            "key": key,
            "label": _plain_label(label),
            "name": _plain_label(raw.get("name") or label),
            "host": host,
            "base_url": str(raw.get("base_url") or ""),
            "adult": adult,
            "enabled": enabled,
            "disabled": not enabled,
            "disabled_reason": disabled_reason,
            "engine": engine,
            "priority": key in {"hianime", "allanime", "animegg", "aniwave", "aniworld", "animeworldind", "zangetsu", "gogo", "tokyoinsider", "animepahe", "animetsu", "aniwatch", "consumet", "aniwatchapi"},
            "state": state,
            "health": state,
            "registry_state": registry_state,
            "fails": fails,
            "last_failure": last_failure,
            "cooldown_remaining": _cooldown(last_failure) if fails >= 2 else 0,
            "probe": "not_probed",
            "probed": False,
            "ok": False,
            "reachable": False,
            "latency_ms": None,
            "note": "not probed yet",
            "breaker": state == "down",
            "last_checked": None,
        })
    return inventory


def source_health_summary(items: Iterable[dict[str, Any]]) -> dict[str, int]:
    items = list(items)
    counts = {key: 0 for key in ("good", "shaky", "down", "unknown", "restricted")}
    for item in items:
        state = item.get("state") or "unknown"
        counts[state] = counts.get(state, 0) + 1
    return {
        "total": len(items),
        **counts,
        "probed": sum(1 for item in items if item.get("probed")),
        "adult": sum(1 for item in items if item.get("adult")),
        "disabled": sum(1 for item in items if item.get("disabled") or item.get("enabled") is False),
        "enabled": sum(1 for item in items if not (item.get("disabled") or item.get("enabled") is False)),
    }


def _error_text(exc: BaseException) -> str:
    text = _clean(str(exc) or exc.__class__.__name__, 180)
    return text or exc.__class__.__name__


def _sync_with_timeout(func, *args, timeout: float):
    """Run a blocking scraper with a hard deadline in a daemon worker.

    Unlike ``asyncio.run`` this also works when a caller already has an event
    loop running.  Timed-out scraper threads are daemonized; their own HTTP
    timeouts remain the final cleanup mechanism.
    """
    timeout = max(0.5, float(timeout))
    outcome: dict[str, Any] = {}

    def target():
        try:
            outcome["value"] = func(*args)
        except BaseException as exc:  # propagate adapter failures to caller
            outcome["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError(f"source probe exceeded {timeout:g}s")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


def probe_source(entry: dict[str, Any], query: str = "naruto", timeout: float = 5.0,
                 allow_adult: bool = False) -> dict[str, Any]:
    """Probe one source without allowing one adapter to break the inventory.

    Adult entries are returned as restricted/skipped unless *both* the caller
    and the global catalog permission allow them.  The web console defaults to
    the restrictive path; no dashboard request can enable adult sources by
    itself.
    """
    key = str(entry.get("id") or entry.get("key") or "")
    result: dict[str, Any] = {
        "id": key, "ok": False, "reachable": False, "probed": True,
        "probe": "error", "latency_ms": None, "note": "not probed",
        "breaker": False, "last_checked": int(time.time()),
    }
    if entry.get("disabled") or entry.get("enabled") is False:
        reason = str(entry.get("disabled_reason") or "disabled after live audit")
        result.update(probe="skipped", note=f"disabled source · {reason}"[:180], probed=False)
        return result
    if entry.get("adult"):
        try:
            from animedl.scraper.catalog import adult_enabled
            permitted = bool(allow_adult and adult_enabled())
        except Exception:
            permitted = False
        if not permitted:
            result.update(state="restricted", health="restricted", probe="skipped",
                          note="adult source · permission required", probed=False)
            return result

    started = time.monotonic()
    try:
        try:
            from anime_sources import breaker_open
            if breaker_open(key):
                result.update(state="down", health="down", probe="breaker",
                              breaker=True, note="circuit breaker open — try again later")
                return result
        except Exception:
            pass

        engine = str(entry.get("engine") or "")
        provider_keys = {
            "hianime", "allanime", "gogo", "zangetsu", "tokyoinsider",
            "animepahe", "aniwave", "aniworld", "animeworldind", "animegg",
            "consumet", "aniwatchapi",
        }
        if engine == "provider" or engine == "remote" or key in provider_keys:
            from anime_sources.base import get_provider
            provider = get_provider(key)
            rows = _sync_with_timeout(provider.search, query, timeout=timeout)
        elif key in ("animetsu", "aniwatch"):
            from animedl.scraper.search import search_anime
            rows = _sync_with_timeout(search_anime, query, key, timeout=timeout)
        elif engine == "catalog":
            from animedl.scraper import anime_sites, catalog
            site = anime_sites.SITES.get(key)
            if site is not None:
                if not callable(site.search):
                    raise RuntimeError("source has no search adapter")
                rows = _sync_with_timeout(site.search, query, timeout=timeout)
            else:
                rows = _sync_with_timeout(
                    lambda: asyncio.run(catalog.search_site(key, query, allow_adult=allow_adult)),
                    timeout=timeout,
                )
        else:
            # Legacy entries without a search adapter still get a useful
            # health signal: a bounded HTTP request to their configured host.
            base = str(entry.get("base_url") or "").strip()
            if base and "://" not in base and "." in base:
                base = "https://" + base
            if not base:
                raise RuntimeError("no probe adapter or base URL configured")
            response = requests.get(base, headers={"User-Agent": USER_AGENT},
                                    timeout=(2, max(1.0, float(timeout))), allow_redirects=True)
            if response.status_code >= 400:
                raise RuntimeError(f"HTTP {response.status_code}")
            rows = []
            result["note"] = f"reachable · HTTP {response.status_code}"

        rows = list(rows or [])
        empty_is_failure = engine == "catalog" or key in ("animetsu", "aniwatch")
        if empty_is_failure and not rows:
            # Most catalog adapters return [] for both a genuine empty search
            # and a failed HTTP fetch.  Never turn that ambiguity into a green
            # health badge; retain the registry's failure/cooldown state.
            try:
                from animedl.scraper import anime_sites
                if key in anime_sites.SITES:
                    anime_sites.mark_bad(key)
                    state = anime_sites.health_state(key)
                else:
                    state = "shaky"
            except Exception:
                state = "shaky"
            result.update(
                ok=False, reachable=False, state=state, health=state,
                probe="empty", note="no results or source unreachable",
                latency_ms=round((time.monotonic() - started) * 1000),
            )
            return result
        try:
            from animedl.scraper import anime_sites
            if key in anime_sites.SITES:
                anime_sites.mark_good(key)
        except Exception:
            pass
        result.update(
            ok=True, reachable=True, state="good", health="good",
            probe="ok" if rows else "empty",
            note=result["note"] if result["note"] != "not probed" else (
                f"{len(rows)} result(s)" if rows else "reachable · 0 results"),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return result
    except Exception as exc:
        try:
            from animedl.scraper import anime_sites
            if key in anime_sites.SITES:
                anime_sites.mark_bad(key)
                state = anime_sites.health_state(key)
            else:
                state = "shaky"
        except Exception:
            state = "shaky"
        try:
            from anime_sources import breaker_open
            breaker = bool(breaker_open(key))
        except Exception:
            breaker = False
        logger.debug("source probe failed for %s: %s", key, exc, exc_info=True)
        result.update(
            state=state, health=state, probe="error", breaker=breaker or state == "down",
            note="source unavailable", latency_ms=round((time.monotonic() - started) * 1000),
        )
        return result


# ---------------------------------------------------------------------------
# Link metadata
# ---------------------------------------------------------------------------
def _validate_remote_url(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise LinkPreviewError("Enter a valid HTTP or HTTPS URL")
    value = value.strip()
    try:
        parsed = urlsplit(value)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except (TypeError, ValueError):
        raise LinkPreviewError("Enter a valid HTTP or HTTPS URL")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise LinkPreviewError("Only HTTP and HTTPS links are supported")
    if parsed.username or parsed.password:
        raise LinkPreviewError("Links containing credentials are not supported")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise LinkPreviewError("The link hostname could not be resolved") from exc
    resolved = False
    for address in addresses:
        try:
            ip = ip_address(address[4][0])
        except (ValueError, IndexError):
            continue
        # is_global is deliberately used instead of a blacklist: it also
        # covers documentation, benchmarking and other special-use ranges on
        # Python versions where those are not marked private.
        if not ip.is_global:
            raise LinkPreviewError("Private and local network links are not allowed")
        resolved = True
    if not resolved:
        raise LinkPreviewError("The link hostname did not resolve to a public address")
    return parsed.geturl()


def _display_url(value: Any, base: str) -> str:
    if not value:
        return ""
    try:
        url = urljoin(base, str(value).strip())
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            return ""
        hostname = parsed.hostname.lower().rstrip(".")
        if hostname == "localhost" or hostname.endswith((".local", ".internal")):
            return ""
        try:
            # Metadata can contain arbitrary URLs.  Do not turn a preview into
            # a browser-side request to a literal loopback/private address.
            if not ip_address(hostname).is_global:
                return ""
        except ValueError:
            pass  # ordinary DNS names are checked by the fetcher when opened
        return url
    except Exception:
        return ""


def _meta_map(soup: BeautifulSoup) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in soup.find_all("meta"):
        key = str(node.get("property") or node.get("name") or "").lower()
        content = node.get("content")
        if key and content and key not in out:
            out[key] = str(content)
    return out


def _json_ld(soup: BeautifulSoup) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or script.get_text() or "{}")
        except (TypeError, ValueError):
            continue
        stack = [data]
        while stack and len(items) < 40:
            current = stack.pop()
            if isinstance(current, list):
                stack.extend(current)
            elif isinstance(current, dict):
                items.append(current)
                stack.extend(current.get("@graph") or [])
    return items


def _json_value(items: list[dict[str, Any]], key: str) -> Any:
    for item in items:
        value = item.get(key)
        if value not in (None, "", []):
            return value
    return None


def _json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple, set)):
        value = [value]
    out = []
    for entry in value:
        if isinstance(entry, dict):
            entry = entry.get("name") or entry.get("url") or entry.get("@id")
        text = _clean(entry, 80)
        if text and text not in out:
            out.append(text)
        if len(out) >= 12:
            break
    return out


def _json_text(value: Any, limit: int = MAX_FIELD) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("title") or value.get("url") or value.get("@id")
    elif isinstance(value, (list, tuple)):
        value = ", ".join(filter(None, (_json_text(entry, 80) for entry in value)))
    return _clean(value, limit)


def parse_link_metadata(document: str, final_url: str) -> dict[str, Any]:
    """Parse a bounded HTML/JSON document into display-safe metadata."""
    if document.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(document)
        except ValueError:
            data = None
        if isinstance(data, dict):
            title = _clean(data.get("title") or data.get("name") or _host(final_url), 180)
            description = _clean(data.get("description") or data.get("summary"), 1200)
            image = _display_url(data.get("image") or data.get("thumbnailUrl"), final_url)
            return {
                "metadata": {
                    "title": title or _host(final_url), "description": description,
                    "image": image, "site_name": _json_text(data.get("publisher") or _host(final_url), 120),
                    "type": _json_text(data.get("@type") or data.get("type") or "web", 60),
                    "url": final_url, "canonical": _display_url(data.get("url"), final_url) or final_url,
                    "keywords": _json_list(data.get("keywords")), "genres": _json_list(data.get("genre")),
                    "author": _json_text(data.get("author"), 120), "published": _clean(data.get("datePublished"), 60),
                    "modified": _clean(data.get("dateModified"), 60), "rating": _clean(data.get("ratingValue"), 40),
                    "year": _clean(data.get("datePublished"), 4), "duration": _clean(data.get("duration"), 60),
                },
                "links": [], "media": [{"type": "image", "url": image}] if image else [],
            }

    soup = BeautifulSoup(document or "", "html.parser")
    meta = _meta_map(soup)
    ld = _json_ld(soup)
    title_node = soup.title
    title = _clean(
        meta.get("og:title") or meta.get("twitter:title") or _json_value(ld, "name")
        or (title_node.get_text() if title_node else "") or _host(final_url), 180,
    )
    description = _clean(
        meta.get("og:description") or meta.get("description") or meta.get("twitter:description")
        or _json_value(ld, "description"), 1200,
    )
    image = _display_url(
        meta.get("og:image") or meta.get("twitter:image") or _json_value(ld, "image"), final_url,
    )
    canonical = _display_url(
        meta.get("og:url") or (soup.find("link", rel="canonical") or {}).get("href"), final_url,
    ) or final_url
    keywords = [part.strip() for part in (meta.get("keywords") or "").split(",") if part.strip()][:12]
    rating = _json_value(ld, "aggregateRating")
    if isinstance(rating, dict):
        rating = rating.get("ratingValue")
    published = _clean(_json_value(ld, "datePublished"), 60)
    return {
        "metadata": {
            "title": title or _host(final_url),
            "description": description,
            "image": image,
            "site_name": _clean(meta.get("og:site_name") or _host(final_url), 120),
            "type": _json_text(meta.get("og:type") or _json_value(ld, "@type") or "web", 60),
            "url": final_url,
            "canonical": canonical,
            "keywords": keywords or _json_list(_json_value(ld, "keywords")),
            "genres": _json_list(_json_value(ld, "genre")),
            "author": _json_text(_json_value(ld, "author"), 120),
            "published": published,
            "modified": _clean(_json_value(ld, "dateModified"), 60),
            "rating": _clean(rating, 40),
            "year": published[:4] if re.match(r"^(19|20)\d{2}", published) else "",
            "duration": _clean(_json_value(ld, "duration"), 60),
        },
        "links": _page_links(soup, final_url),
        "media": _page_media(soup, final_url, image),
    }


def _page_links(soup: BeautifulSoup, base: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        url = _display_url(anchor.get("href"), base)
        if not url or url in seen:
            continue
        seen.add(url)
        text = _clean(anchor.get_text(" ", strip=True), 120) or _host(url)
        out.append({"text": text, "url": url})
        if len(out) >= MAX_LINKS:
            break
    return out


def _page_media(soup: BeautifulSoup, base: str, primary_image: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    if primary_image:
        out.append({"type": "image", "url": primary_image})
        seen.add(primary_image)
    for node in soup.find_all(["img", "video", "source"]):
        node_type = str(node.get("type") or "")
        kind = "video" if node.name == "video" or (node.name == "source" and node_type.startswith("video")) else "image"
        if node.name == "video" and not node.get("src") and not node.get("poster"):
            continue
        url = _display_url(node.get("src") or node.get("poster"), base)
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"type": kind, "url": url})
        if len(out) >= 12:
            break
    return out


def fetch_link_metadata(url: str, timeout: float = 8.0) -> dict[str, Any]:
    """Fetch and parse one public HTTP(S) page with bounded size/redirects."""
    current = _validate_remote_url(url)
    response = None
    try:
        for _ in range(4):
            response = requests.get(
                current,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/json;q=0.9"},
                timeout=(3, max(1.0, float(timeout))),
                allow_redirects=False,
                stream=True,
            )
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                response.close()
                response = None
                if not location:
                    raise LinkPreviewError("The upstream redirect did not include a location")
                current = _validate_remote_url(urljoin(current, location))
                continue
            break
        if response is None:
            raise LinkPreviewError("Too many redirects")
        if response.status_code >= 400:
            raise LinkPreviewError(f"Upstream returned HTTP {response.status_code}")
        content_type = (response.headers.get("Content-Type") or "text/html").split(";", 1)[0].lower()
        if content_type not in ("text/html", "application/xhtml+xml", "application/json", "text/json", "text/plain"):
            raise LinkPreviewError("The link did not return a readable web page")
        length = response.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > MAX_HTML_BYTES:
            raise LinkPreviewError("The page is too large to preview")
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_content(chunk_size=8192):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_HTML_BYTES:
                raise LinkPreviewError("The page is too large to preview")
            chunks.append(chunk)
        raw = b"".join(chunks)
        encoding = response.encoding or "utf-8"
        document = raw.decode(encoding, "replace")
        parsed = parse_link_metadata(document, current)
        parsed.update(ok=True, url=current, fetched_at=datetime.now(timezone.utc).isoformat())
        return parsed
    except LinkPreviewError:
        raise
    except requests.RequestException as exc:
        raise LinkPreviewError(f"Could not fetch the link: {_error_text(exc)}") from exc
    except Exception as exc:
        logger.debug("link preview failed: %s", exc)
        raise LinkPreviewError("The link preview could not be read") from exc
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
