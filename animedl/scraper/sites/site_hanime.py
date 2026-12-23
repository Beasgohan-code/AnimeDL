"""HAnime.tv anime source adapter (hanime)."""
from .. import anime_sites as _core

site = _core._mk('hanime', 'HAnime.tv', True, _core._hanime_search, _core._hanime_series)
