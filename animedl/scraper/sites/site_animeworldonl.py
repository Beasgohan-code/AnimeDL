"""Anime World India anime source adapter (animeworldonl)."""
from .. import anime_sites as _core

site = _core._generic_site('animeworldonl', 'Anime World India', 'https://animeworld.onl', '/?s={q}', '/series/|/anime/')
