from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from .base import VideoScraper, soup, clean, slug_of


_IFRAME_RE = re.compile(r'<iframe[^>]+src=["\']([^"\']+)["\']', re.I)
_SOURCE_RE = re.compile(r'<source[^>]+src=["\']([^"\']+\.(?:m3u8|mp4))[^"\']*["\']', re.I)
_M3U8_RE = re.compile(r'["\'](https?://[^"\']+?\.m3u8[^"\']*)["\']', re.I)
_MP4_RE = re.compile(r'["\'](https?://[^"\']+?\.mp4[^"\']*)["\']', re.I)
_BAD_IFRAME = ("disqus", "google", "facebook", "twitter", "ads", "doubleclick")

class AdultVideoSite(VideoScraper):
    """Shared behaviour for the WordPress/WP-Script style hentai tubes."""

    adult = True

    # Several candidates are tried in order until one returns results.
    search_paths: List[str] = ["/?s={q}"]
    card_sels: List[str] = [
        ".video-block", ".item", "article", ".post", ".thumb-block", ".ml-item",
    ]
    title_sels: List[str] = [".title", ".name", "h2", "h3", ".entry-title"]
    episode_sels: List[str] = [
        ".eplister li a", ".episodios a", ".episode-list a", ".ep-item a",
    ]

    async def search(self, query: str = "") -> List[Dict[str, Any]]:
        for path in self.search_paths:
            url = self.url + path.format(q=self.q(query))
            for card in self.card_sels:
                try:
                    res = await self._cards(
                        url, card, title_sel=", ".join(self.title_sels), limit=15
                    )
                except Exception as exc:
                    logger.debug(f"[{self.sf}] search {card}: {exc}")
                    continue
                if res:
                    return res
        return []

    async def get_series(self, sid: str) -> Optional[Dict[str, Any]]:
        page = sid if str(sid).startswith("http") else f"{self.url}/{str(sid).strip('/')}"
        html = await self.html(page)
        if not html:
            return None
        s = soup(html)

        h1 = s.select_one("h1, .entry-title, .video-title")
        title = clean(h1.get_text()) if h1 else slug_of(page).replace("-", " ").title()
        og = s.select_one('meta[property="og:image"]')

        episodes: List[Dict[str, Any]] = []
        seen: set = set()
        for sel in self.episode_sels:
            for a in s.select(sel):
                href = a.get("href")
                if not href:
                    continue
                full = self.abs_url(href)
                if full in seen or full.rstrip("/") == page.rstrip("/"):
                    continue
                seen.add(full)
                label = clean(a.get_text()) or f"Episode {len(episodes) + 1}"
                m = re.search(r"(\d+(?:\.\d+)?)", label) or re.search(r"-(\d+)/?$", full)
                episodes.append(
                    {
                        "id": slug_of(full),
                        "num": m.group(1) if m else str(len(episodes) + 1),
                        "title": label[:80],
                        "url": full,
                    }
                )
            if episodes:
                break

        if not episodes:
            # Single-video page: treat the page itself as episode 1.
            episodes = [{"id": slug_of(page), "num": "1", "title": title, "url": page}]
        else:
            episodes.reverse()  # these themes list newest first

        return {
            "id": slug_of(page),
            "title": title,
            "url": page,
            "cover": (og.get("content") if og else "") or "",
            "adult": True,
            "src": self.sf,
            "kind": "video",
            "episodes": episodes,
        }

    async def get_episode(self, url: str) -> Optional[Dict[str, Any]]:
        """Find a direct stream; fall back to the page for yt-dlp generic."""
        page = url if url.startswith("http") else self.abs_url(url)

        # hanime-plugin may own this URL outright — let yt-dlp handle it.
        try:
            from services.hplugin import supports

            if supports(page):
                return {
                    "title": self.name,
                    "page_url": page,
                    "stream_url": None,
                    "headers": self.headers,
                    "extractor": "hanime-plugin",
                }
        except Exception:
            pass

        html = await self.html(page)
        if html:
            for rx in (_SOURCE_RE, _M3U8_RE, _MP4_RE):
                m = rx.search(html)
                if m:
                    return {
                        "title": self.name,
                        "page_url": page,
                        "stream_url": self.abs_url(m.group(1)),
                        "headers": {**self.headers, "Referer": page},
                    }
            for m in _IFRAME_RE.finditer(html):
                src = m.group(1)
                if any(b in src.lower() for b in _BAD_IFRAME):
                    continue
                return {
                    "title": self.name,
                    "page_url": self.abs_url(src),
                    "stream_url": None,
                    "headers": {**self.headers, "Referer": page},
                }

        return {
            "title": self.name,
            "page_url": page,
            "stream_url": None,
            "headers": self.headers,
        }
