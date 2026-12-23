from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class OppaiStreamWebs(AdultVideoSite):
    """oppai.stream — handled by hanime-plugin's OppaiStream extractor."""

    name = "Oppai.stream"
    sf = "oppai"
    search_paths = ["/actions/search.php?text={q}", "/?s={q}"]
    card_sels = ["article", ".episode-shown", ".item"]

    def __init__(self):
        super().__init__()
        self.url = "https://oppai.stream"

    async def get_episode(self, url: str) -> Optional[Dict[str, Any]]:
        return {
            "title": self.name,
            "page_url": url if url.startswith("http") else self.abs_url(url),
            "stream_url": None,
            "headers": self.headers,
            "extractor": "hanime-plugin/OppaiStream",
        }
