"""HentaiZilla anime source adapter (hzilla)."""
from .. import anime_sites as _core

site = _core._generic_site('hzilla', 'HentaiZilla', 'https://hentaizilla.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
