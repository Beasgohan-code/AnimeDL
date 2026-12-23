"""AnimeFenix anime source adapter (animefenix)."""
from .. import anime_sites as _core

site = _core._generic_site('animefenix', 'AnimeFenix', 'https://animefenix2.tv', '/?s={q}', '/anime/')
