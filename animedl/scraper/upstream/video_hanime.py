from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class HAnimeTVWebs(AdultVideoSite):
    """hanime.tv — public search API; playback via hanime-plugin's HanimeTV IE."""

    name = "HAnime.tv"
    sf = "hanime"

    def __init__(self):
        super().__init__()
        self.url = "https://hanime.tv"
        self.api = "https://search.htv-services.com"

    async def search(self, query: str = "") -> List[Dict[str, Any]]:
        import json

        payload = {
            "search_text": query,
            "tags": [],
            "tags_mode": "AND",
            "brands": [],
            "blacklist": [],
            "order_by": "created_at_unix",
            "ordering": "desc",
            "page": 0,
        }
        try:
            raw = await self.post(self.api, rjson=True, json=payload, headers=self.headers)
            if not raw:
                return []
            hits = raw.get("hits")
            hits = json.loads(hits) if isinstance(hits, str) else (hits or [])
            out = []
            for hit in hits[:20]:
                slug = hit.get("slug")
                if not slug:
                    continue
                out.append(
                    {
                        "id": slug,
                        "title": hit.get("name") or slug,
                        "url": f"{self.url}/videos/hentai/{slug}",
                        "cover": hit.get("cover_url") or hit.get("poster_url") or "",
                        "src": self.sf,
                        "adult": True,
                        "kind": "video",
                    }
                )
            return out
        except Exception as exc:
            logger.error(f"[hanime] search: {exc}")
            return []

    async def get_series(self, sid: str) -> Optional[Dict[str, Any]]:
        slug = slug_of(sid) if str(sid).startswith("http") else sid
        page = f"{self.url}/videos/hentai/{slug}"
        title, cover, episodes = slug.replace("-", " ").title(), "", []
        try:
            data = await self.get(
                f"{self.url}/rapi/v7/video?id={slug}", rjson=True, headers=self.headers
            )
            if data:
                hv = data.get("hentai_video") or {}
                title = hv.get("name") or title
                cover = hv.get("cover_url") or ""
                for fr in data.get("hentai_franchise_hentai_videos") or []:
                    fslug = fr.get("slug")
                    if not fslug:
                        continue
                    episodes.append(
                        {
                            "id": fslug,
                            "num": str(len(episodes) + 1),
                            "title": fr.get("name") or fslug,
                            "url": f"{self.url}/videos/hentai/{fslug}",
                        }
                    )
        except Exception as exc:
            logger.debug(f"[hanime] get_series api: {exc}")

        if not episodes:
            episodes = [{"id": slug, "num": "1", "title": title, "url": page}]
        return {
            "id": slug,
            "title": title,
            "url": page,
            "cover": cover,
            "adult": True,
            "src": self.sf,
            "kind": "video",
            "episodes": episodes,
        }

    async def get_episode(self, url: str) -> Optional[Dict[str, Any]]:
        # Always defer to hanime-plugin's HanimeTV extractor (AES token flow).
        return {
            "title": self.name,
            "page_url": url if url.startswith("http") else self.abs_url(url),
            "stream_url": None,
            "headers": self.headers,
            "extractor": "hanime-plugin/HanimeTV",
        }
