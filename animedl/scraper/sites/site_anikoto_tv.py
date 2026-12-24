"""Anikoto.tv anime source adapter (anikoto_tv)."""
from .. import anime_sites as _core

site = _core._generic_site('anikoto_tv', 'Anikoto.tv', 'https://anikoto.tv', '/filter?keyword={q}', r'/watch/|/anime/')
