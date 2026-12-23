"""AnimeOnline anime source adapter (animeonline)."""
from .. import anime_sites as _core

site = _core._generic_site('animeonline', 'AnimeOnline', 'https://animeonline.cc', '/?s={q}', '/anime/')
