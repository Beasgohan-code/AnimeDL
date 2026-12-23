"""AnimeUnity anime source adapter (animeunity)."""
from .. import anime_sites as _core

site = _core._generic_site('animeunity', 'AnimeUnity', 'https://animeunity.so', '/?s={q}', '/anime/')
