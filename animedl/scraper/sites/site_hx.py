"""HentaiX anime source adapter (hx)."""
from .. import anime_sites as _core

site = _core._generic_site('hx', 'HentaiX', 'https://hentaix.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
