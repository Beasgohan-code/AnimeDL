"""Anime4i anime source adapter (anime4i)."""
from .. import anime_sites as _core

site = _core._generic_site('anime4i', 'Anime4i', 'https://anime4i.com', '/?s={q}', r'/anime/')
