"""JKAnime anime source adapter (jkanimebz)."""
from .. import anime_sites as _core

site = _core._generic_site('jkanimebz', 'JKAnime', 'https://jkanime.bz', '/buscar?q={q}', '/anime/')
