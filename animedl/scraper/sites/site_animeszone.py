"""AnimesZone anime source adapter (animeszone)."""
from .. import anime_sites as _core

site = _core._generic_site('animeszone', 'AnimesZone', 'https://animeszone.net', '/?s={q}', '/anime/')
