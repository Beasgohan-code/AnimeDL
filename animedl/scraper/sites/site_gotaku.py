"""Gotaku anime source adapter (gotaku)."""
from .. import anime_sites as _core

site = _core._generic_site('gotaku', 'Gotaku', 'https://gotaku.to', '/?q={q}', '/anime/|/watch/')
