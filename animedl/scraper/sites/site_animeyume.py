"""AnimeYume anime source adapter (animeyume)."""
from .. import anime_sites as _core

site = _core._generic_site('animeyume', 'AnimeYume', 'https://animeyume.com', '/?s={q}', '/anime/')
