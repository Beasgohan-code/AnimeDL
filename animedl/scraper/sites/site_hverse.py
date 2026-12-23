"""Hentaverse anime source adapter (hverse)."""
from .. import anime_sites as _core

site = _core._mk('hverse', 'Hentaverse', True, _core._hentaverse_search, _core._hentaverse_series)
