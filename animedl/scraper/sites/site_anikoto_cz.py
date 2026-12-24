"""Anikoto.cz anime source adapter (anikoto_cz)."""
from .. import anime_sites as _core

site = _core._generic_site('anikoto_cz', 'Anikoto.cz', 'https://anikoto.cz', '/filter?keyword={q}', r'/watch/|/anime/')
