"""Ani.pm anime source adapter (anipm)."""
from .. import anime_sites as _core

site = _core._generic_site('anipm', 'Ani.pm', 'https://ani.pm', '/?q={q}', '/anime/|/watch/')
