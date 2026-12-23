"""AnimeKage anime source adapter (animekage)."""
from .. import anime_sites as _core

site = _core._generic_site('animekage', 'AnimeKage', 'https://animekage.com', '/?s={q}', '/anime/')
