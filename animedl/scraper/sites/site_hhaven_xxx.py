"""HentaiHaven.xxx anime source adapter (hhaven_xxx)."""
from .. import anime_sites as _core

site = _core._generic_site('hhaven_xxx', 'HentaiHaven.xxx', 'https://hentaihaven.xxx', '/?s={q}', r'/watch/', adult=True)
