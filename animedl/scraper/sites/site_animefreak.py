"""AnimeFreak anime source adapter (animefreak)."""
from .. import anime_sites as _core

site = _core._generic_site('animefreak', 'AnimeFreak', 'https://animefreak.tv', '/?s={q}', '/anime/')
