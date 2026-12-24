"""HentaiHaven.li anime source adapter (hhaven_li)."""
from .. import anime_sites as _core

site = _core._generic_site('hhaven_li', 'HentaiHaven.li', 'https://hentaihaven.li', '/?s={q}', '/series/[a-z0-9-]+', adult=True)
