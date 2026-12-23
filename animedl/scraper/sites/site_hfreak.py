"""HentaiFreak anime source adapter (hfreak)."""
from .. import anime_sites as _core

site = _core._generic_site('hfreak', 'HentaiFreak', 'https://hentaifreak.org', '/?s={q}', '/video|/watch|/hentai/', adult=True)
