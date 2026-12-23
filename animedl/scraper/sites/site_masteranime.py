"""MasterAnime anime source adapter (masteranime)."""
from .. import anime_sites as _core

site = _core._generic_site('masteranime', 'MasterAnime', 'https://masteranime.vip', '/?s={q}', '/anime/')
