"""HentaiOk anime source adapter (hentaiok)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaiok', 'HentaiOk', 'https://hentaiok.com', '/?s={q}', '/[a-z0-9-]+$', adult=True)
