"""Miruro anime source adapter (miruro)."""
from .. import anime_sites as _core

site = _core._generic_site('miruro', 'Miruro', 'https://miruro.to', '/?q={q}', '/anime/|/watch/')
