"""AnimeOwl anime source adapter (animeowl)."""
from .. import anime_sites as _core

site = _core._generic_site('animeowl', 'AnimeOwl', 'https://animeowl.to', '/?s={q}', '/anime/|/watch/')
