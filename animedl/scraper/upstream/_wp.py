from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from .base import VideoScraper, soup, clean, slug_of


class _WPAnimeSite(VideoScraper):
    """Shared scraper for the common WordPress anime themes."""

    adult = False
    search_path = "/?s={q}"
    card_sel = "article, .bs, .listupd .bsx, .item"
    title_sel = ".tt, .title, h2, h3"
    ep_link_sel = ".eplister li a, .episodios a, .eps a, ul.episodios li a"

    async def search(self, query: str = "") -> List[Dict[str, Any]]:
        try:
            url = self.url + self.search_path.format(q=self.q(query))
            return await self._cards(
                url, self.card_sel, title_sel=self.title_sel, limit=15
            )
        except Exception as exc:
            logger.error(f"[{self.sf}] search: {exc}")
            return []

    async def get_series(self, sid: str) -> Optional[Dict[str, Any]]:
        page = sid if str(sid).startswith("http") else f"{self.url}/anime/{sid}/"
        html = await self.html(page)
        if not html:
            return None
        s = soup(html)
        h1 = s.select_one("h1")
        title = clean(h1.get_text()) if h1 else slug_of(page)
        og = s.select_one('meta[property="og:image"]')

        episodes = []
        for a in s.select(self.ep_link_sel):
            href = a.get("href")
            if not href:
                continue
            label = clean(a.get_text()) or f"Episode {len(episodes) + 1}"
            m = re.search(r"(\d+(?:\.\d+)?)", label)
            episodes.append(
                {
                    "id": slug_of(href),
                    "num": m.group(1) if m else str(len(episodes) + 1),
                    "title": label,
                    "url": self.abs_url(href),
                }
            )
        episodes.reverse()  # sites list newest first
        if not episodes:
            episodes = [{"id": "1", "num": "1", "title": title, "url": page}]
        return {
            "id": slug_of(page),
            "title": title,
            "url": page,
            "cover": og.get("content") if og else "",
            "adult": False,
            "src": self.sf,
            "kind": "video",
            "episodes": episodes,
        }
