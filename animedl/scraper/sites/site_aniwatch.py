"""AniWatch anime source adapter (aniwatch)."""
from .. import anime_sites as _core

site = _core._generic_site('aniwatch', 'AniWatch', 'https://aniwatch.to', '/?s={q}', '/anime/|/watch/')
