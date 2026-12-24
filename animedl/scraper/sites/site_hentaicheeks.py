"""HentaiCheeks anime source adapter (hentaicheeks)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaicheeks', 'HentaiCheeks', 'https://hentaicheeks.com', '/?s={q}', '/watch/[a-z0-9-]+', adult=True)
