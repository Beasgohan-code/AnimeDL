"""AnimeKage2 anime source adapter (animekage2)."""
from .. import anime_sites as _core

site = _core._generic_site('animekage2', 'AnimeKage2', 'https://animekage.com', '/?s={q}', '/anime/')
