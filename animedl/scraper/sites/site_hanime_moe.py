"""Hanime.moe anime source adapter (hanime_moe)."""
from .. import anime_sites as _core

site = _core._generic_site('hanime_moe', 'Hanime.moe', 'https://hanime.moe', '/?s={q}', '/series/[a-z0-9-]+', adult=True)
