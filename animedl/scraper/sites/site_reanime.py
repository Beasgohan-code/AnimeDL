"""Re:ANIME anime source adapter (reanime)."""
from .. import anime_sites as _core

site = _core._generic_site('reanime', 'Re:ANIME', 'https://reanime.cz', '/?q={q}', '/anime/|/watch/')
