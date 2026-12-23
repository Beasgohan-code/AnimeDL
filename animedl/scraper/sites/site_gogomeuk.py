"""Gogoanime.me.uk anime source adapter (gogomeuk)."""
from .. import anime_sites as _core

site = _core._generic_site('gogomeuk', 'Gogoanime.me.uk', 'https://gogoanime.me.uk', '/?s={q}', '/anime/|/watch/')
