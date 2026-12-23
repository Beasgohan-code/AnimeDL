"""AnimeFLV anime source adapter (animeflv)."""
from .. import anime_sites as _core

site = _core._generic_site('animeflv', 'AnimeFLV', 'https://www3.animeflv.net', '/browse?q={q}', '/anime/')
