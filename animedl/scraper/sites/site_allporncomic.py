"""AllPornComic anime source adapter (allporncomic)."""
from .. import anime_sites as _core

site = _core._generic_site('allporncomic', 'AllPornComic', 'https://allporncomic.com', '/?s={q}', '/porncomic/[a-z0-9-]+/?$', adult=True)
