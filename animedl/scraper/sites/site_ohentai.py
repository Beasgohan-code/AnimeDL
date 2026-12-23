"""Ohentai anime source adapter (ohentai)."""
from .. import anime_sites as _core

site = _core._generic_site('ohentai', 'Ohentai', 'https://ohentai.org', '/?s={q}', '/video|/watch|/hentai/', adult=True)
