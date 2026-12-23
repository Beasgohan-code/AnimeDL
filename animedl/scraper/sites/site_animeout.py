"""AnimeOut anime source adapter (animeout)."""
from .. import anime_sites as _core

site = _core._generic_site('animeout', 'AnimeOut', 'https://animeout.xyz', '/?s={q}', '/anime/')
