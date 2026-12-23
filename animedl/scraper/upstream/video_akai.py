from __future__ import annotations
import re
import json
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, quote_plus
from loguru import logger
from ._wp import _WPAnimeSite


class AnimeKaiWebs(_WPAnimeSite):
    name = "AnimeKai"
    sf = "akai"
    search_path = "/browser?keyword={q}"
    card_sel = ".aitem, .film_list-wrap .flw-item"
    title_sel = ".title, .film-name"

    def __init__(self):
        super().__init__()
        self.url = "https://animekai.to"
