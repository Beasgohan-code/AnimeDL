"""HentaiCity anime source adapter (hcity)."""
from .. import anime_sites as _core

site = _core._mk('hcity', 'HentaiCity', True, _core._hcity_search, _core._hcity_series)
