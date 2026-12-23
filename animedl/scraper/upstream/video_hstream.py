from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class HStreamWebs(AdultVideoSite):
    """hstream.moe — subtitle-rich source; engine remuxes eng.ass into MKV."""

    name = "HStream.moe"
    sf = "hstream"
    search_paths = ["/search?s={q}"]
    card_sels = [".items .item", "article", ".card"]
    has_subs = True

    def __init__(self):
        super().__init__()
        self.url = "https://hstream.moe"

    async def get_episode(self, url: str) -> Optional[Dict[str, Any]]:
        return {
            "title": self.name,
            "page_url": url if url.startswith("http") else self.abs_url(url),
            "stream_url": None,
            "headers": self.headers,
            "extractor": "hanime-plugin/Hstream",
            "subtitles": True,
        }
