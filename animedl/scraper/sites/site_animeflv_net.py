"""AnimeFLV.net anime source adapter (animeflv_net)."""
from .. import anime_sites as _core

site = _core._generic_site('animeflv_net', 'AnimeFLV.net', 'https://animeflv.net', '/browse?q={q}', '/anime/')
