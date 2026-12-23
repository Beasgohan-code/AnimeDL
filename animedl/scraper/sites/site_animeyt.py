"""AnimeYT anime source adapter (animeyt)."""
from .. import anime_sites as _core

site = _core._generic_site('animeyt', 'AnimeYT', 'https://animeyt.com', '/?s={q}', '/anime/')
