"""HentaiPros anime source adapter (hpros)."""
from .. import anime_sites as _core

site = _core._mk('hpros', 'HentaiPros', True, _core._hpros_search, _core._hpros_series)
