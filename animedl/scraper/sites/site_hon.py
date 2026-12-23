"""HentaiOn anime source adapter (hon)."""
from .. import anime_sites as _core

site = _core._generic_site('hon', 'HentaiOn', 'https://hentaion.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
