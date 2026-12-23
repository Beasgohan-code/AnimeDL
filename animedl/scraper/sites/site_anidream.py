"""AniDream anime source adapter (anidream)."""
from .. import anime_sites as _core

site = _core._generic_site('anidream', 'AniDream', 'https://anidream.to', '/?s={q}', '/anime/')
