"""Animex anime source adapter (animex)."""
from .. import anime_sites as _core

site = _core._generic_site('animex', 'Animex', 'https://animex.one', '/?s={q}', '/anime/')
