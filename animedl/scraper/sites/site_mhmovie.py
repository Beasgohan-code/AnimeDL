"""MyHentaiMovie anime source adapter (mhmovie)."""
from .. import anime_sites as _core

site = _core._mk('mhmovie', 'MyHentaiMovie', True, _core._mhmovie_search, _core._mhmovie_series)
