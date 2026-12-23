"""HentaiShare anime source adapter (hshare)."""
from .. import anime_sites as _core

site = _core._generic_site('hshare', 'HentaiShare', 'https://hentaishare.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
