"""Kaido anime source adapter (kaido)."""
from .. import anime_sites as _core

site = _core._generic_site('kaido', 'Kaido', 'https://kaido.to', '/?s={q}', '/anime/|/watch/')
