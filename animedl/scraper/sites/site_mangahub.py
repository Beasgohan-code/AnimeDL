"""MangaHub anime source adapter (mangahub)."""
from .. import anime_sites as _core

site = _core._generic_site('mangahub', 'MangaHub', 'https://mangahub.io', '/search?q={q}', '/manga/[a-z0-9-]+', adult=True)
