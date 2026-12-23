"""AniWave.cx anime source adapter (aniwavecx)."""
from .. import anime_sites as _core

site = _core._generic_site('aniwavecx', 'AniWave.cx', 'https://aniwave.cx', '/filter?keyword={q}', '/watch/')
