"""HentaiHaven.co anime source adapter (hhaven_co)."""
from .. import anime_sites as _core

site = _core._mk('hhaven_co', 'HentaiHaven.co', True, _core._hhaven_co_search, _core._hhaven_co_series)
