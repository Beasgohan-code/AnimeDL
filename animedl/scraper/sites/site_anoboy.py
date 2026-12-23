"""Anoboy anime source adapter (anoboy)."""
from .. import anime_sites as _core

site = _core._generic_site('anoboy', 'Anoboy', 'https://anoboy.cfd', '/?s={q}', '/anime/')
