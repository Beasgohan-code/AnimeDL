"""Hentai4You anime source adapter (h4you)."""
from .. import anime_sites as _core

site = _core._generic_site('h4you', 'Hentai4You', 'https://hentai4you.org', '/?s={q}', '/video|/watch|/hentai/', adult=True)
