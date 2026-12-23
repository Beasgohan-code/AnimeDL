# ============================================================================
#  AnimeDL — bounded in-memory state
# ============================================================================
#  The bot keeps a handful of per-user dicts (last search results, the episode
#  list being browsed, pending retry queries …). They used to be plain dicts,
#  so every user who ever touched the bot left an entry behind for the life of
#  the process — a slow, unbounded leak on a long-running deployment.
#
#  Entries here are BoundedDicts: least-recently-used entries are evicted past
#  a cap, and stale sessions expire on a TTL. The mapping interface is
#  unchanged, so existing `d[user_id] = …` code keeps working.
# ============================================================================

from __future__ import annotations

import time
from collections import OrderedDict


class BoundedDict(OrderedDict):
    """LRU-capped dict with an optional per-entry TTL.

    >>> d = BoundedDict(maxsize=2)
    >>> d["a"] = 1; d["b"] = 2; d["c"] = 3
    >>> list(d)          # "a" was least recently used
    ['b', 'c']
    """

    def __init__(self, maxsize: int = 512, ttl: float | None = None):
        super().__init__()
        self.maxsize = max(1, int(maxsize))
        self.ttl = ttl
        self._stamps = {}

    # -- TTL helpers -------------------------------------------------------
    def _live(self, key) -> bool:
        if self.ttl is None:
            return True
        stamp = self._stamps.get(key)
        if stamp is None or time.monotonic() - stamp <= self.ttl:
            return True
        OrderedDict.pop(self, key, None)
        self._stamps.pop(key, None)
        return False

    # -- mapping interface -------------------------------------------------
    def __setitem__(self, key, value):
        OrderedDict.__setitem__(self, key, value)
        self._stamps[key] = time.monotonic()
        self.move_to_end(key)
        while len(self) > self.maxsize:
            old, _ = OrderedDict.popitem(self, last=False)
            self._stamps.pop(old, None)

    def __getitem__(self, key):
        if not self._live(key):
            raise KeyError(key)
        value = OrderedDict.__getitem__(self, key)
        self.move_to_end(key)
        return value

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key):
        return self._live(key) and OrderedDict.__contains__(self, key)

    def pop(self, key, *default):
        self._stamps.pop(key, None)
        return OrderedDict.pop(self, key, *default)

    def setdefault(self, key, default=None):
        if key in self:
            return self[key]
        self[key] = default
        return default

    def prune(self) -> int:
        """Drop expired entries; returns how many were removed."""
        if self.ttl is None:
            return 0
        now = time.monotonic()
        dead = [k for k, t in self._stamps.items() if now - t > self.ttl]
        for key in dead:
            OrderedDict.pop(self, key, None)
            self._stamps.pop(key, None)
        return len(dead)


# ---------------------------------------------------------------------------
# Per-user session state: generous caps (the bot is effectively single-tenant)
# but bounded, so a flood of unique users cannot grow memory forever.
# ---------------------------------------------------------------------------
SESSION_TTL = 6 * 60 * 60        # 6h — a browsing session older than this is stale
SEARCH_TTL = 60 * 60             # 1h — search results go stale faster

current_urls = BoundedDict(maxsize=2048, ttl=SESSION_TTL)
user_episodes = BoundedDict(maxsize=1024, ttl=SESSION_TTL)
user_search_results = BoundedDict(maxsize=2048, ttl=SEARCH_TTL)
user_search_queries = BoundedDict(maxsize=2048, ttl=SEARCH_TTL)
user_search_pages = BoundedDict(maxsize=2048, ttl=SEARCH_TTL)
user_search_sources = BoundedDict(maxsize=2048, ttl=SEARCH_TTL)
user_result_details = BoundedDict(maxsize=1024, ttl=SEARCH_TTL)
user_range_data = BoundedDict(maxsize=1024, ttl=SESSION_TTL)

# ── Continue-watching & info lookups ──
user_watch_next = BoundedDict(maxsize=2048, ttl=SESSION_TTL)
user_ani_search = BoundedDict(maxsize=1024, ttl=SEARCH_TTL)
pending_queries = BoundedDict(maxsize=2048, ttl=SEARCH_TTL)

# ── Ongoing auto-download toggle ─.─
# ongoing_enabled = False # Can be toggled via /settings
