"""Anime Nexus anime source adapter (animenexus)."""
from .. import anime_sites as _core

site = _core._generic_site('animenexus', 'Anime Nexus', 'https://anime.nexus', '/?q={q}', '/anime/|/series/')
