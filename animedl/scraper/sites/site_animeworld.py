"""AnimeWorld anime source adapter (animeworld)."""
from .. import anime_sites as _core

site = _core._generic_site('animeworld', 'AnimeWorld', 'https://www.animeworld.ac', '/search?keyword={q}', '/play/|/anime/')
