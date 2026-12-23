"""HentaiPlay anime source adapter (hplay)."""
from .. import anime_sites as _core

site = _core._generic_site('hplay', 'HentaiPlay', 'https://hentaiplay.net', '/?s={q}', '/hentai/', adult=True)
