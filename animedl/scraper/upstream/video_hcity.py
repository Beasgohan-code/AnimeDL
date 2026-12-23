from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class HentaiCityWebs(AdultVideoSite):
    name = "Hentai City"
    sf = "hcity"
    search_paths = ["/search/{q}/", "/?q={q}", "/?s={q}"]
    card_sels = [".video-block", ".thumb-block", ".item", "article"]

    def __init__(self):
        super().__init__()
        self.url = "https://hentaicity.com"
