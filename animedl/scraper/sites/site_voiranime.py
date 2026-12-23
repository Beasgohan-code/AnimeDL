"""VoirAnime anime source adapter (voiranime)."""
from .. import anime_sites as _core

site = _core._generic_site('voiranime', 'VoirAnime', 'https://voiranime.to', '/?s={q}', '/anime/')
