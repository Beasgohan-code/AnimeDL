"""WatchAnime anime source adapter (watchanime)."""
from .. import anime_sites as _core

site = _core._generic_site('watchanime', 'WatchAnime', 'https://watchanime.dev', '/?q={q}', '/anime/|/watch/')
