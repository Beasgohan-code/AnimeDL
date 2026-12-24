"""HentaiHaven.red anime source adapter (hhaven_red)."""
from .. import anime_sites as _core

site = _core._generic_site('hhaven_red', 'HentaiHaven.red', 'https://hentaihaven.red', '/?s={q}', r'/watch/', adult=True)
