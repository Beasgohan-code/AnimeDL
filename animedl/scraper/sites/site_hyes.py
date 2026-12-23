"""HentaiYes anime source adapter (hyes)."""
from .. import anime_sites as _core

site = _core._mk('hyes', 'HentaiYes', True, _core._hyes_search, _core._hyes_series)
