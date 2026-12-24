"""Hentai.stream anime source adapter (hentai_stream)."""
from .. import anime_sites as _core

site = _core._generic_site('hentai_stream', 'Hentai.stream', 'https://hentai.stream', '/?s={q}', '/video/[a-z0-9-]+', adult=True)
