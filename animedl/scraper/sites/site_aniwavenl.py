"""AniWave.nl anime source adapter (aniwavenl)."""
from .. import anime_sites as _core

site = _core._generic_site('aniwavenl', 'AniWave.nl', 'https://aniwave.nl', '/?s={q}', '/anime/|/watch/')
