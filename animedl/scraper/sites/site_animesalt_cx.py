"""AnimeSalt anime source adapter (animesalt)."""
from .. import anime_sites as _core

site = _core._generic_site('animesalt_cx', 'AnimeSalt', 'https://animesalt.cx', '/?s={q}', r'/series/|/watch/')
