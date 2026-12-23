"""AnimeFan anime source adapter (animefan)."""
from .. import anime_sites as _core

site = _core._generic_site('animefan', 'AnimeFan', 'https://animefan.tv', '/?s={q}', '/anime/')
