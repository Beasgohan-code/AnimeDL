"""AnimeSaturn.tv anime source adapter (animesaturn_tv)."""
from .. import anime_sites as _core

site = _core._generic_site('animesaturn_tv', 'AnimeSaturn.tv', 'https://animesaturn.tv', '/?s={q}', '/anime/')
