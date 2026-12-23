"""AnimeFenix2 anime source adapter (animefenix2)."""
from .. import anime_sites as _core

site = _core._generic_site('animefenix2', 'AnimeFenix2', 'https://animefenix2.tv', '/?s={q}', '/anime/')
