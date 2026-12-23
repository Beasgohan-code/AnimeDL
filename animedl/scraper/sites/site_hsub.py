"""HentaiSub anime source adapter (hsub)."""
from .. import anime_sites as _core

site = _core._generic_site('hsub', 'HentaiSub', 'https://hentaisub.com', '/?s={q}', '/video|/watch|/hentai/', adult=True)
