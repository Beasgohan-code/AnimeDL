"""HentaiGasm anime source adapter (hgasm)."""
from .. import anime_sites as _core

site = _core._mk('hgasm', 'HentaiGasm', True, _core._hgasm_search, _core._hgasm_series)
