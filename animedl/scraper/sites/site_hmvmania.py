"""HMV Mania anime source adapter (hmvmania)."""
from .. import anime_sites as _core

site = _core._mk('hmvmania', 'HMV Mania', True, _core._hmvmania_search, _core._hmvmania_series)
