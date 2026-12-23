"""Aniflix anime source adapter (aniflix)."""
from .. import anime_sites as _core

site = _core._generic_site('aniflix', 'Aniflix', 'https://aniflix.uno', '/?q={q}', '/anime/')
