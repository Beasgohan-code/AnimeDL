"""HStream.moe anime source adapter (hstream_moe)."""
from .. import anime_sites as _core

site = _core._generic_site('hstream_moe', 'HStream.moe', 'https://hstream.moe', '/search?q={q}', r'/hentai/', adult=True)
