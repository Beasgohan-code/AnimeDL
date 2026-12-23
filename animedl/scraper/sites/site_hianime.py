"""HiAnime anime source adapter (hianime)."""
from .. import anime_sites as _core

site = _core._generic_site('hianime', 'HiAnime', 'https://hianime.to', '/?s={q}', '/anime/|/watch/')
