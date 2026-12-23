"""AnimeFire anime source adapter (animefire)."""
from .. import anime_sites as _core

site = _core._generic_site('animefire', 'AnimeFire', 'https://animefire.tv', '/?s={q}', '/anime/')
