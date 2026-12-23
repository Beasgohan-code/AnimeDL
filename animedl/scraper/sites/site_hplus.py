"""HentaiPlus anime source adapter (hplus)."""
from .. import anime_sites as _core

site = _core._generic_site('hplus', 'HentaiPlus', 'https://hentaiplus.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
