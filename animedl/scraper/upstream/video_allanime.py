from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from .base import VideoScraper, soup, clean, slug_of


class AllAnimeWebs(VideoScraper):
    """allanime.to — GraphQL API, returns episode lists reliably."""

    name = "AllAnime"
    sf = "allanime"
    adult = False

    def __init__(self):
        super().__init__()
        self.url = "https://allanime.day"
        self.api = "https://api.allanime.day/api"

    @property
    def headers(self) -> Dict[str, str]:
        h = super().headers
        h["Referer"] = "https://allanime.day/"
        return h

    async def _gql(self, query: str, variables: dict):
        import json

        try:
            data = await self.get(
                self.api,
                rjson=True,
                headers=self.headers,
                params={"variables": json.dumps(variables), "query": query},
            )
        except Exception as exc:
            logger.debug(f"[allanime] gql: {exc}")
            return None
        # Cloudflare / error pages come back as HTML, not the GraphQL envelope.
        return data if isinstance(data, dict) else None

    async def search(self, query: str = "") -> List[Dict[str, Any]]:
        gql = """
        query($search: SearchInput, $limit: Int, $page: Int) {
          shows(search: $search, limit: $limit, page: $page) {
            edges { _id name thumbnail availableEpisodes }
          }
        }"""
        data = await self._gql(
            gql,
            {
                "search": {"allowAdult": False, "allowUnknown": False, "query": query},
                "limit": 20,
                "page": 1,
            },
        )
        if not data:
            return []
        out = []
        payload = data.get("data")
        payload = payload if isinstance(payload, dict) else {}
        shows = payload.get("shows")
        shows = shows if isinstance(shows, dict) else {}
        edges = shows.get("edges")
        for show in (edges if isinstance(edges, list) else []):
            if not isinstance(show, dict):
                continue
            sid = show.get("_id")
            if not sid:
                continue
            out.append(
                {
                    "id": sid,
                    "title": show.get("name") or sid,
                    "url": f"{self.url}/anime/{sid}",
                    "cover": show.get("thumbnail") or "",
                    "src": self.sf,
                    "adult": False,
                    "kind": "video",
                }
            )
        return out

    async def get_series(self, sid: str) -> Optional[Dict[str, Any]]:
        sid = slug_of(sid) if str(sid).startswith("http") else sid
        gql = """
        query($showId: String!) {
          show(_id: $showId) {
            _id name thumbnail availableEpisodesDetail
          }
        }"""
        data = await self._gql(gql, {"showId": sid})
        show = ((data or {}).get("data") or {}).get("show") or {}
        if not show:
            return None
        detail = show.get("availableEpisodesDetail") or {}
        nums = detail.get("sub") or detail.get("dub") or detail.get("raw") or []

        def sort_key(x):
            try:
                return float(x)
            except Exception:
                return 0.0

        episodes = [
            {
                "id": f"{sid}:{n}",
                "num": str(n),
                "title": f"Episode {n}",
                "url": f"{self.url}/watch/{sid}/{n}",
            }
            for n in sorted(nums, key=sort_key)
        ]
        return {
            "id": sid,
            "title": show.get("name") or sid,
            "url": f"{self.url}/anime/{sid}",
            "cover": show.get("thumbnail") or "",
            "adult": False,
            "src": self.sf,
            "kind": "video",
            "episodes": episodes,
        }
