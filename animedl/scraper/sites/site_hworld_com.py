"""HentaiWorld.com anime source adapter (hworld_com)."""
from .. import anime_sites as _core

site = _core._generic_site('hworld_com', 'HentaiWorld.com', 'https://hentaiworld.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
