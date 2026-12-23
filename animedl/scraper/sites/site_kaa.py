"""KickAssAnime anime source adapter (kaa)."""
from .. import anime_sites as _core

site = _core._generic_site('kaa', 'KickAssAnime', 'https://kaa.al', '/?q={q}', '/anime/|/watch/')
