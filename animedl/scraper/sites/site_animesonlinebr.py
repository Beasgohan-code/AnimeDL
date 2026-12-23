"""AnimesOnlineBR anime source adapter (animesonlinebr)."""
from .. import anime_sites as _core

site = _core._generic_site('animesonlinebr', 'AnimesOnlineBR', 'https://animesonlinebr.com.br', '/?s={q}', '/anime/')
