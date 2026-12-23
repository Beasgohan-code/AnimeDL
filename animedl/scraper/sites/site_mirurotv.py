"""Miruro.tv anime source adapter (mirurotv)."""
from .. import anime_sites as _core

site = _core._generic_site('mirurotv', 'Miruro.tv', 'https://www.miruro.tv', '/?q={q}', '/anime/|/watch/')
