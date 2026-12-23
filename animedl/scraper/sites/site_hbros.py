"""HentaiBros anime source adapter (hbros)."""
from .. import anime_sites as _core

site = _core._mk('hbros', 'HentaiBros', True, _core._hbros_search, _core._hbros_series)
