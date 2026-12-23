"""Oploverz anime source adapter (oploverz)."""
from .. import anime_sites as _core

site = _core._generic_site('oploverz', 'Oploverz', 'https://oploverz.in', '/?s={q}', '/anime/|/episodes?/|/category/')
