"""AniTaku.to anime source adapter (anitaku_to)."""
from .. import anime_sites as _core

site = _core._generic_site('anitaku_to', 'AniTaku.to', 'https://anitaku.to', '/?s={q}', '/anime/|/category/')
