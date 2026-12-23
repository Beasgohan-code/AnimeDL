"""WatchAnime.to anime source adapter (watchanime_to)."""
from .. import anime_sites as _core

site = _core._generic_site('watchanime_to', 'WatchAnime.to', 'https://watchanime.to', '/?s={q}', '/anime/|/watch/|/category/')
