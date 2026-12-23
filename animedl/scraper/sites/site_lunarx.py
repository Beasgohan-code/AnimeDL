"""Lunar anime source adapter (lunarx)."""
from .. import anime_sites as _core

site = _core._generic_site('lunarx', 'Lunar', 'https://lunarx.cz', '/?q={q}', '/anime/|/watch/')
