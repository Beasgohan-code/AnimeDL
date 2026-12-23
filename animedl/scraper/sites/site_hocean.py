"""HentaiOcean anime source adapter (hocean)."""
from .. import anime_sites as _core

site = _core._mk('hocean', 'HentaiOcean', True, _core._hocean_search, _core._hocean_series)
