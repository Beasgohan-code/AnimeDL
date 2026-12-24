"""Hanime.red anime source adapter (hanime_red)."""
from .. import anime_sites as _core

site = _core._generic_site('hanime_red', 'Hanime.red', 'https://hanime.red', '/search?q={q}', '/serie/[a-z0-9-]+', adult=True)
