"""HentaiStream anime source adapter (hstream2)."""
from .. import anime_sites as _core

site = _core._mk('hstream2', 'HentaiStream', True, _core._hstream_search, _core._hstream_series)
