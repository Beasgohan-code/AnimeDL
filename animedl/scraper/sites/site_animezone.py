"""AnimeZone anime source adapter (animezone)."""
from .. import anime_sites as _core

site = _core._generic_site('animezone', 'AnimeZone', 'https://animezone.pl', '/szukaj?q={q}', r'/pl/series/')
