"""GogoAnime3 anime source adapter (gogoanime3)."""
from .. import anime_sites as _core

site = _core._generic_site('gogoanime3', 'GogoAnime3', 'https://gogoanime3.co', '/?s={q}', '/anime/|/category/')
