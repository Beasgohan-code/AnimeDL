from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._adult import AdultVideoSite


class OnlyHentaiStuffWebs(AdultVideoSite):
    name = "OnlyHentaiStuff"
    sf = "ohstuff"
    search_paths = ["/?s={q}"]

    def __init__(self):
        super().__init__()
        self.url = "https://onlyhentaistuff.com"
