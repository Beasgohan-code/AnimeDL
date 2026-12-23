"""Enma anime source adapter (enma)."""
from .. import anime_sites as _core

site = _core._generic_site('enma', 'Enma', 'https://enma.lol', '/?q={q}', '/anime/|/watch/')
