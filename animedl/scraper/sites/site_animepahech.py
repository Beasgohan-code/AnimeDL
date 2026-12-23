"""AnimePahe.ch anime source adapter (animepahech)."""
from .. import anime_sites as _core

site = _core._generic_site('animepahech', 'AnimePahe.ch', 'https://animepahe.ch', '/?s={q}', '/series/')
