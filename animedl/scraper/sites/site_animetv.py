"""AnimeTV anime source adapter (animetv)."""
from .. import anime_sites as _core

site = _core._generic_site('animetv', 'AnimeTV', 'https://animetv.to', '/?s={q}', '/anime/|/watch/')
