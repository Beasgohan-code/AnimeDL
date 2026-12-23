"""HentaiRose.net anime source adapter (hrose_net)."""
from .. import anime_sites as _core

site = _core._generic_site('hrose_net', 'HentaiRose.net', 'https://hentairose.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
