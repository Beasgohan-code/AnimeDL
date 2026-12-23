"""HentaiMama anime source adapter (hmama)."""
from .. import anime_sites as _core

site = _core._mk('hmama', 'HentaiMama', True, _core._hmama_search, _core._hmama_series)
