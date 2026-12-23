"""AnimeSuge.cz anime source adapter (animesugecz)."""
from .. import anime_sites as _core

site = _core._generic_site('animesugecz', 'AnimeSuge.cz', 'https://animesuge.cz', '/filter?keyword={q}', '/anime/|/watch/')
