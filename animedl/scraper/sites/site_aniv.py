"""ANIV.TV anime source adapter (aniv)."""
from .. import anime_sites as _core

site = _core._generic_site('aniv', 'ANIV.TV', 'https://aniv.tv', '/search?q={q}', '/watch/')
