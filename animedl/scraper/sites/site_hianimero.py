"""HiAnime.ro anime source adapter (hianimero)."""
from .. import anime_sites as _core

site = _core._generic_site('hianimero', 'HiAnime.ro', 'https://hianime.ro', '/?s={q}', '/anime/|/watch/')
