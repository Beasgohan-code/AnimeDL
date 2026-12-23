"""AnimesOnline anime source adapter (animesonline)."""
from .. import anime_sites as _core

site = _core._generic_site('animesonline', 'AnimesOnline', 'https://animesonline.cc', '/?s={q}', '/anime/')
