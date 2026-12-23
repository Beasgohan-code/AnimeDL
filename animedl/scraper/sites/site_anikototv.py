"""Anikoto.tv anime source adapter (anikototv)."""
from .. import anime_sites as _core

site = _core._generic_site('anikototv', 'Anikoto.tv', 'https://anikototv.bz', '/filter?keyword={q}', '/anime/|/watch/')
