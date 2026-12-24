"""HentaiHD anime source adapter (hentaihd)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaihd', 'HentaiHD', 'https://hentaihd.net', '/?s={q}', '/anime/[a-z0-9-]+/?$', adult=True)
