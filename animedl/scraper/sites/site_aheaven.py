"""AnimeHeaven anime source adapter (aheaven)."""
from .. import anime_sites as _core

site = _core._mk('aheaven', 'AnimeHeaven', False, _core._ah_search, _core._ah_series)
