"""Anistream anime source adapter (anistream)."""
from .. import anime_sites as _core

site = _core._generic_site('anistream', 'Anistream', 'https://anistream.one', '/?q={q}', '/anime/|/watch/')
