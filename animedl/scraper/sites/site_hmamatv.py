"""HentaiMama.tv anime source adapter (hmamatv)."""
from .. import anime_sites as _core

site = _core._mk('hmamatv', 'HentaiMama.tv', True, _core._hmamatv_search, _core._hmamatv_series)
