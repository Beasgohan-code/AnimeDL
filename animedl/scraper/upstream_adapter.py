"""Adapt the newer upstream video scraper classes to the anime catalog interface."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from . import anime_sites
from .upstream import VIDEO_SOURCES

log = logging.getLogger(__name__)

# These keys already have a dedicated adapter in the 127-site catalog or are
# implemented by catalog.py's AllAnime/AnimePahe built-ins.
_CANONICAL = {"akai": "animekai"}
_SKIP = {"allanime", "pahe"}


def _run(awaitable):
    """Run an upstream async scraper from the catalog's worker thread."""
    return asyncio.run(awaitable)


class UpstreamAdapter:
    def __init__(self, key: str, cls):
        self.key = key
        self.instance = cls()
        self.name = self.instance.name
        self.adult = bool(getattr(self.instance, "adult", False))
        self.base_url = getattr(self.instance, "url", "")

    def search(self, query: str) -> list[dict[str, Any]]:
        rows = _run(self.instance.search(query)) or []
        out = []
        for raw in rows:
            if not isinstance(raw, dict) or not raw.get("title"):
                continue
            ident = str(raw.get("id") or raw.get("url") or "")
            if not ident:
                continue
            out.append({
                **raw,
                "id": f"{self.key}:{ident}",
                "title": str(raw.get("title") or ident),
                "url": str(raw.get("url") or ident),
                "cover": str(raw.get("cover") or ""),
                "source": self.name,
                "site": self.key,
                "adult": self.adult,
                "type": "ANIME",
            })
        return out

    def series(self, sid: str) -> dict[str, Any] | None:
        info = _run(self.instance.get_series(sid))
        if not info:
            return None
        info = dict(info)
        info["id"] = f"{self.key}:{sid}"
        info["source"] = self.name
        info["site"] = self.key
        info["adult"] = self.adult
        info["episodes"] = [dict(row) for row in (info.get("episodes") or []) if row.get("url")]
        return info

    def sources(self, ep_url: str, hash_: str = "") -> list[str]:
        info = _run(self.instance.get_episode(ep_url)) or {}
        # Only a real stream is returned.  A page URL is not playable by the
        # downloader, so it must not be passed on as one.
        url = info.get("stream_url")
        return [url] if isinstance(url, str) and url.startswith("http") else []


def install_upstream() -> int:
    """Register non-duplicate video sites and return the number added."""
    added = 0
    for cls in VIDEO_SOURCES:
        probe = cls()
        sf = str(getattr(probe, "sf", "")).lower()
        if sf in _SKIP:
            continue
        key = _CANONICAL.get(sf, sf)
        if key in anime_sites.SITES:
            continue
        adapter = UpstreamAdapter(key, cls)
        anime_sites.SITES[key] = anime_sites.Site(
            key=key, name=adapter.name, adult=adapter.adult,
            search=adapter.search, series=adapter.series, sources=adapter.sources,
            prefix=key, base_url=adapter.base_url,
        )
        added += 1
    return added
