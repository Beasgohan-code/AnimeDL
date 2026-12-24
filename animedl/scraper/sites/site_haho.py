"""Haho anime source adapter (haho)."""
from .. import anime_sites as _core

site = _core._mk('haho', 'Haho', True, _core._haho_search, _core._haho_series)
