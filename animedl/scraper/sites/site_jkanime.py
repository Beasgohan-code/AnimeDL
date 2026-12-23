"""JKAnime.net anime source adapter (jkanime)."""
from .. import anime_sites as _core

site = _core._generic_site('jkanime', 'JKAnime.net', 'https://jkanime.net', '/buscar/{q}', '/anime/')
