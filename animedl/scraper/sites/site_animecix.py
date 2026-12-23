"""AnimeCix anime source adapter (animecix)."""
from .. import anime_sites as _core

site = _core._generic_site('animecix', 'AnimeCix', 'https://animecix.net', '/?q={q}', '/anime/|/watch/')
