"""HentaiHaven anime source adapter (hhaven)."""
from .. import anime_sites as _core

site = _core._mk('hhaven', 'HentaiHaven', True, _core._hhaven_search, _core._hhaven_series)
