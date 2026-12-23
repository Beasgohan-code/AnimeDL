"""AnimeUltima anime source adapter (animeultima)."""
from .. import anime_sites as _core

site = _core._generic_site('animeultima', 'AnimeUltima', 'https://animeultima.to', '/?s={q}', '/anime/')
