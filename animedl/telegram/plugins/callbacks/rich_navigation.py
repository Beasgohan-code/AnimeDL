"""Register shared rich-card callbacks with Wzgram's plugin loader.

Wzgram discovers unbound handlers by scanning ``animedl.telegram.plugins``.
The callback functions live beside their card renderers in ``rich_cards.py``;
importing them here makes those handlers visible to the scanner exactly once.
"""

from animedl.telegram.rich_cards import (
    anime_feeds,
    feeds_menu,
    help_page,
    rss_feeds,
    rss_feeds_page,
    search_page,
    start_search,
)

__all__ = (
    "anime_feeds",
    "feeds_menu",
    "help_page",
    "rss_feeds",
    "rss_feeds_page",
    "search_page",
    "start_search",
)
