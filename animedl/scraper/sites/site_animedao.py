"""AnimeDao anime source adapter (animedao)."""
from .. import anime_sites as _core

site = _core._generic_site('animedao', 'AnimeDao', 'https://animedao.to', '/?s={q}', '/anime/')
