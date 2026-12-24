"""HenVids anime source adapter (henvids)."""
from .. import anime_sites as _core

site = _core._generic_site('henvids', 'HenVids', 'https://henvids.com', '/search?q={q}', '/hentai/[a-z0-9-]+', adult=True)
