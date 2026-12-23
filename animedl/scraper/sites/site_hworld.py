"""HentaiWorld anime source adapter (hworld)."""
from .. import anime_sites as _core

site = _core._mk('hworld', 'HentaiWorld', True, _core._hworld_search, _core._hworld_series)
