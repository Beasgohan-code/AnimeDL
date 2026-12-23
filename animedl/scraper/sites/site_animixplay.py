"""AniMixPlay anime source adapter (animixplay)."""
from .. import anime_sites as _core

site = _core._generic_site('animixplay', 'AniMixPlay', 'https://animixplay.to', '/?s={q}', '/anime/|/watch/')
