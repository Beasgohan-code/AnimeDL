"""AnimeGo anime source adapter (animego)."""
from .. import anime_sites as _core

site = _core._generic_site('animego', 'AnimeGo', 'https://animego.org', '/search?q={q}', '/anime/')
