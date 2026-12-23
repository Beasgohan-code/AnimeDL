"""Hentai.tv anime source adapter (htv)."""
from .. import anime_sites as _core

site = _core._generic_site('htv', 'Hentai.tv', 'https://hentai.tv', '/?s={q}', '/video|/watch|/hentai/', adult=True)
