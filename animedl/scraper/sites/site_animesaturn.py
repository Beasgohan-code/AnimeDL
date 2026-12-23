"""AnimeSaturn anime source adapter (animesaturn)."""
from .. import anime_sites as _core

site = _core._generic_site('animesaturn', 'AnimeSaturn', 'https://www.animesaturn.net', '/filter?key={q}', '/anime/')
