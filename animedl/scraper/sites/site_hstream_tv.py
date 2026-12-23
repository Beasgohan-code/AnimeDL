"""HStream.tv anime source adapter (hstream_tv)."""
from .. import anime_sites as _core

site = _core._generic_site('hstream_tv', 'HStream.tv', 'https://hstream.tv', '/?s={q}', '/video|/watch|/hentai/', adult=True)
