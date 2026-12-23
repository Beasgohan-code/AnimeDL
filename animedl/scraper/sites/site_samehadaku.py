"""Samehadaku anime source adapter (samehadaku)."""
from .. import anime_sites as _core

site = _core._generic_site('samehadaku', 'Samehadaku', 'https://samehadaku.to', '/?s={q}', '/anime/|/episodes?/|/category/')
