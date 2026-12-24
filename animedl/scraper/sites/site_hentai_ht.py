"""Hentai.ht anime source adapter (hentai_ht)."""
from .. import anime_sites as _core

site = _core._generic_site('hentai_ht', 'Hentai.ht', 'https://hentai.ht', '/catalog?q={q}', '/title/\\d+', adult=True)
