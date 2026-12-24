"""AsmHentai anime source adapter (asmhentai)."""
from .. import anime_sites as _core

site = _core._mk('asmhentai', 'AsmHentai', True, _core._asmhentai_search, _core._asmhentai_series)
