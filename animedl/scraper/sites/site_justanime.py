"""JustAnime anime source adapter (justanime)."""
from .. import anime_sites as _core

site = _core._generic_site('justanime', 'JustAnime', 'https://justanime.to', '/?s={q}', '/anime/')
