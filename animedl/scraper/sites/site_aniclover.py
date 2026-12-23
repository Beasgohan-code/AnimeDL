"""AniClover anime source adapter (aniclover)."""
from .. import anime_sites as _core

site = _core._generic_site('aniclover', 'AniClover', 'https://aniclover.cc', '/?q={q}', '/anime/|/watch/')
