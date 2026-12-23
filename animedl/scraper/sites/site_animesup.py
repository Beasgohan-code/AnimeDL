"""AnimesUp anime source adapter (animesup)."""
from .. import anime_sites as _core

site = _core._generic_site('animesup', 'AnimesUp', 'https://animesup.net', '/?s={q}', '/anime/')
