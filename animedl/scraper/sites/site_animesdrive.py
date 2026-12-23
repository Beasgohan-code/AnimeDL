"""AnimesDrive anime source adapter (animesdrive)."""
from .. import anime_sites as _core

site = _core._generic_site('animesdrive', 'AnimesDrive', 'https://animesdrive.com', '/?s={q}', '/anime/')
