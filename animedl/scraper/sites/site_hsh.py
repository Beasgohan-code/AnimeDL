"""Hentai.sh anime source adapter (hsh)."""
from .. import anime_sites as _core

site = _core._mk('hsh', 'Hentai.sh', True, _core._hsh_search, _core._hsh_series)
