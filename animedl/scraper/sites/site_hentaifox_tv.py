"""HentaiFox.tv anime source adapter (hentaifox_tv)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaifox_tv', 'HentaiFox.tv', 'https://hentaifox.tv', '/?s={q}', '/video/[a-z0-9-]+', adult=True)
