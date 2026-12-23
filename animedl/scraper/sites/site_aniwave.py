"""AniWave anime source adapter (aniwave)."""
from .. import anime_sites as _core

site = _core._generic_site('aniwave', 'AniWave', 'https://aniwave.to', '/?s={q}', '/anime/|/watch/')
