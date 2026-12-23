"""HentaiPulse.net anime source adapter (hpulse_net)."""
from .. import anime_sites as _core

site = _core._generic_site('hpulse_net', 'HentaiPulse.net', 'https://hentaipulse.net', '/?s={q}', '/video|/watch|/hentai/', adult=True)
