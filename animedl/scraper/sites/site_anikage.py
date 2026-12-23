"""Anikage anime source adapter (anikage)."""
from .. import anime_sites as _core

site = _core._generic_site('anikage', 'Anikage', 'https://anikage.cc', '/?s={q}', '/anime/')
