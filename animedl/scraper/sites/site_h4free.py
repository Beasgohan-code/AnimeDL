"""Hentai4Free anime source adapter (h4free)."""
from .. import anime_sites as _core

site = _core._mk('h4free', 'Hentai4Free', True, _core._hentai4free_search, _core._hentai4free_series)
