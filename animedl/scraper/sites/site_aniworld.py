"""AniWorld anime source adapter (aniworld)."""
from .. import anime_sites as _core

site = _core._generic_site('aniworld', 'AniWorld', 'https://aniworld.to', '/search?q={q}', '/anime/|/stream/')
