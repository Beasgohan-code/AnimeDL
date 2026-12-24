"""HentaiSea anime source adapter (hentaisea)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaisea', 'HentaiSea', 'https://hentaisea.com', '/search?q={q}', '/video/[a-z0-9-]+', adult=True)
