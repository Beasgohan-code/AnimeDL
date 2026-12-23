"""JJBA anime source adapter (jjba)."""
from .. import anime_sites as _core

site = _core._generic_site('jjba', 'JJBA', 'https://jjba.lol', '/?q={q}', '/anime/|/watch/')
