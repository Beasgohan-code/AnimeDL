"""AnimeVSub anime source adapter (animevsub)."""
from .. import anime_sites as _core

site = _core._generic_site('animevsub', 'AnimeVSub', 'https://animevsub.tv', '/?s={q}', '/anime/|/watch/')
