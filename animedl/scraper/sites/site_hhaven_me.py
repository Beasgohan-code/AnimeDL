"""HentaiHaven.me anime source adapter (hhaven_me)."""
from .. import anime_sites as _core

site = _core._generic_site('hhaven_me', 'HentaiHaven.me', 'https://v2.hentaihaven.me', '/?s={q}', '/hentai/[a-z0-9-]+', adult=True)
