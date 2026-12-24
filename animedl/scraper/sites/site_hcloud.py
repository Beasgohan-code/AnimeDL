"""HentaiCloud anime source adapter (hcloud)."""
from .. import anime_sites as _core

site = _core._generic_site('hcloud', 'HentaiCloud', 'https://hentaicloud.com', '/?s={q}', r'/video/', adult=True)
