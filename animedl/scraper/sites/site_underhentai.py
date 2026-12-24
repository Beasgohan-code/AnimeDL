"""UnderHentai anime source adapter (underhentai)."""
from .. import anime_sites as _core

site = _core._mk('underhentai', 'UnderHentai', True, _core._underhentai_search, _core._underhentai_series)
