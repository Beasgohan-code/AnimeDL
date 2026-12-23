"""AnimeFLV.io anime source adapter (animeflvio)."""
from .. import anime_sites as _core

site = _core._generic_site('animeflvio', 'AnimeFLV.io', 'https://animeflv.io', '/?q={q}', '/anime/')
