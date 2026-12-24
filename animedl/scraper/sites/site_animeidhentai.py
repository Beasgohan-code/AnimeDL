"""AnimeID Hentai anime source adapter (animeidhentai)."""
from .. import anime_sites as _core

site = _core._generic_site('animeidhentai', 'AnimeID Hentai', 'https://animeidhentai.com', '/?s={q}', '-episode-\\d+(?:[/?#]|$)', adult=True)
