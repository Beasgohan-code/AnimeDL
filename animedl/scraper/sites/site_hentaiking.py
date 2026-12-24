"""HentaiKing anime source adapter (hentaiking)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaiking', 'HentaiKing', 'https://hentaiking.com', '/?s={q}', '/hentai/[a-z0-9-]+/?$', adult=True)
