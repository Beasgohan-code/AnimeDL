"""GogoAnimeHD anime source adapter (gogoanimehd)."""
from .. import anime_sites as _core

site = _core._generic_site('gogoanimehd', 'GogoAnimeHD', 'https://gogoanimehd.to', '/search.html?keyword={q}', '/category/|/watch/')
