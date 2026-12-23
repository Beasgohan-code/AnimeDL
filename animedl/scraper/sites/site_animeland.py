"""AnimeLand anime source adapter (animeland)."""
from .. import anime_sites as _core

site = _core._generic_site('animeland', 'AnimeLand', 'https://animeland.us', '/?s={q}', '/anime/')
