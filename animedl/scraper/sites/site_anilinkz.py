"""AniLinkz anime source adapter (anilinkz)."""
from .. import anime_sites as _core

site = _core._generic_site('anilinkz', 'AniLinkz', 'https://anilinkz.to', '/?s={q}', '/anime/')
