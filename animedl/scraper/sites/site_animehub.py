"""AnimeHub anime source adapter (animehub)."""
from .. import anime_sites as _core

site = _core._generic_site('animehub', 'AnimeHub', 'https://animehub.to', '/?s={q}', '/anime/')
