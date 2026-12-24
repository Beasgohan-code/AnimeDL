"""Hentai4K anime source adapter (hentai4k)."""
from .. import anime_sites as _core

site = _core._generic_site('hentai4k', 'Hentai4K', 'https://hentai4k.com', '/?s={q}', '/video/[0-9]+/[a-z0-9-]+', adult=True)
