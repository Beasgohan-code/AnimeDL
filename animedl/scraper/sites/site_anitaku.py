"""Anitaku anime source adapter (anitaku)."""
from .. import anime_sites as _core

site = _core._generic_site('anitaku', 'Anitaku', 'https://anitaku.to', '/search.html?keyword={q}', '/category/|/watch/')
