"""AnimeID anime source adapter (animeid)."""
from .. import anime_sites as _core

site = _core._generic_site('animeid', 'AnimeID', 'https://animeid.to', '/?s={q}', '/anime/|/watch/')
