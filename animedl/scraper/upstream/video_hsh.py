from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class HentaiShWebs(AdultVideoSite):
    name = "Hentai.sh"
    sf = "hsh"
    search_paths = ["/?s={q}", "/search?q={q}"]

    def __init__(self):
        super().__init__()
        self.url = "https://hentai.sh"
