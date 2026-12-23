"""AnimeSuge anime source adapter (animesuge)."""
from .. import anime_sites as _core

site = _core._generic_site('animesuge', 'AnimeSuge', 'https://animesuge.to', '/?s={q}', '/anime/|/watch/')
