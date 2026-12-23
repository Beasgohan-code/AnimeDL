from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._wp import _WPAnimeSite


class GogoAnimeWebs(_WPAnimeSite):
    name = "GogoAnime"
    sf = "gogo"
    search_path = "/search.html?keyword={q}"
    card_sel = ".items li, .last_episodes li"
    title_sel = ".name, p.name"

    def __init__(self):
        super().__init__()
        self.url = "https://anitaku.io"
