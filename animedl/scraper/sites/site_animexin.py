"""AnimeXin anime source adapter (animexin)."""
from .. import anime_sites as _core

site = _core._generic_site('animexin', 'AnimeXin', 'https://animexin.dev', '/?s={q}', r'/anime/')
