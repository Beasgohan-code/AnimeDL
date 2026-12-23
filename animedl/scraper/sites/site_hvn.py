"""HentaiVN anime source adapter (hvn)."""
from .. import anime_sites as _core

site = _core._generic_site('hvn', 'HentaiVN', 'https://hentaivn.tv', '/?s={q}', '/video|/watch|/hentai/', adult=True)
