"""Oppai.stream anime source adapter (oppai)."""
from .. import anime_sites as _core

site = _core._mk('oppai', 'Oppai.stream', True, _core._oppai_search, _core._oppai_series)
