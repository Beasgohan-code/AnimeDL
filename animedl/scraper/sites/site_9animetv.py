"""9AnimeTV anime source adapter (9animetv)."""
from .. import anime_sites as _core

site = _core._generic_site('9animetv', '9AnimeTV', 'https://9animetv.to', '/?s={q}', '/anime/|/watch/')
