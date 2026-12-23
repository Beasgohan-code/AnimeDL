"""AniDap anime source adapter (anidap)."""
from .. import anime_sites as _core

site = _core._generic_site('anidap', 'AniDap', 'https://anidap.lol', '/?q={q}', '/anime/|/watch/')
