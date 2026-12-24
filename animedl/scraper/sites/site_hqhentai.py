"""HQHentai anime source adapter (hqhentai)."""
from .. import anime_sites as _core

site = _core._generic_site('hqhentai', 'HQHentai', 'https://hqhentai.net', '/?s={q}', 'hqhentai\\.net/(?!busca)[a-z0-9]+-[a-z0-9-]+/?$', adult=True)
