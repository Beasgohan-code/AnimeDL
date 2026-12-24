from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from .base import VideoScraper, soup, clean, slug_of


class AnimePaheWebs(VideoScraper):
    """animepahe.com — clean JSON API, good quality releases."""

    name = "AnimePahe"
    sf = "pahe"
    adult = False

    def __init__(self):
        super().__init__()
        self.url = "https://animepahe.com"

    @property
    def headers(self) -> Dict[str, str]:
        h = super().headers
        h["Cookie"] = "__ddg2_=1"
        return h

    async def search(self, query: str = "") -> List[Dict[str, Any]]:
        try:
            data = await self.get(
                f"{self.url}/api",
                rjson=True,
                cs=True,
                headers=self.headers,
                params={"m": "search", "q": query},
            )
            if not data:
                return []
            out = []
            for item in (data.get("data") or [])[:20]:
                sess = item.get("session")
                if not sess:
                    continue
                out.append(
                    {
                        "id": sess,
                        "title": item.get("title") or sess,
                        "url": f"{self.url}/anime/{sess}",
                        "cover": item.get("poster") or "",
                        "src": self.sf,
                        "adult": False,
                        "kind": "video",
                    }
                )
            return out
        except Exception as exc:
            logger.error(f"[pahe] search: {exc}")
            return []

    async def get_series(self, sid: str) -> Optional[Dict[str, Any]]:
        sid = slug_of(sid) if str(sid).startswith("http") else sid
        episodes: List[Dict[str, Any]] = []
        title = sid
        try:
            page = 1
            while page <= 5:
                data = await self.get(
                    f"{self.url}/api",
                    rjson=True,
                    cs=True,
                    headers=self.headers,
                    params={"m": "release", "id": sid, "sort": "episode_asc", "page": page},
                )
                if not data or not data.get("data"):
                    break
                for ep in data["data"]:
                    num = ep.get("episode")
                    sess = ep.get("session")
                    episodes.append(
                        {
                            "id": str(sess),
                            "num": str(num),
                            "title": f"Episode {num}",
                            "url": f"{self.url}/play/{sid}/{sess}",
                        }
                    )
                if page >= (data.get("last_page") or 1):
                    break
                page += 1
        except Exception as exc:
            logger.error(f"[pahe] get_series: {exc}")
        return {
            "id": sid,
            "title": title,
            "url": f"{self.url}/anime/{sid}",
            "cover": "",
            "adult": False,
            "src": self.sf,
            "kind": "video",
            "episodes": episodes,
        }
