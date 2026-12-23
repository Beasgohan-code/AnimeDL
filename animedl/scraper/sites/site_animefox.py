"""AnimeFox anime source adapter (animefox)."""
from .. import anime_sites as _core

site = _core._generic_site('animefox', 'AnimeFox', 'https://animefox.to', '/?s={q}', '/anime/|/watch/|/category/')
