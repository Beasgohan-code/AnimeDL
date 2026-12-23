from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class HentaiOceanWebs(AdultVideoSite):
    name = "Hentai Ocean"
    sf = "hocean"
    search_paths = ["/?s={q}", "/search/{q}/"]

    def __init__(self):
        super().__init__()
        self.url = "https://hentaiocean.com"
