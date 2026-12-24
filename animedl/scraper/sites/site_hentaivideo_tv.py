"""HentaiVideo.tv anime source adapter (hentaivideo_tv)."""
from .. import anime_sites as _core

site = _core._generic_site('hentaivideo_tv', 'HentaiVideo.tv', 'https://www.hentaivideo.tv', '/?s={q}', 'hentaivideo\\.tv/[a-z0-9]+-[a-z0-9-]+/?$', adult=True)
