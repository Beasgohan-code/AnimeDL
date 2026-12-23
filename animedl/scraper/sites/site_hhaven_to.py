"""HentaiHaven.to anime source adapter (hhaven_to)."""
from .. import anime_sites as _core

site = _core._generic_site('hhaven_to', 'HentaiHaven.to', 'https://hentaihaven.to', '/?s={q}', '/video|/watch|/hentai/', adult=True)
