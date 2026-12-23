"""AnimeZ anime source adapter (animez)."""
from .. import anime_sites as _core

site = _core._generic_site('animez', 'AnimeZ', 'https://animez.to', '/?s={q}', '/anime/|/watch/')
