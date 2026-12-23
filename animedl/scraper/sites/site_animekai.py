"""AnimeKai anime source adapter (animekai)."""
from .. import anime_sites as _core

site = _core._generic_site('animekai', 'AnimeKai', 'https://animekai.to', '/?s={q}', '/anime/|/watch/')
