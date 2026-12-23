"""9AnimeHD anime source adapter (9animehd)."""
from .. import anime_sites as _core

site = _core._generic_site('9animehd', '9AnimeHD', 'https://9animehd.to', '/?s={q}', '/anime/|/watch/')
