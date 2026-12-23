"""AnimeTake anime source adapter (animetake)."""
from .. import anime_sites as _core

site = _core._generic_site('animetake', 'AnimeTake', 'https://animetake.tv', '/?s={q}', '/anime/')
