"""Effective permission for the optional 18+ anime catalog.

``ALLOW_ADULT`` is the owner-controlled master switch (also persisted by the
admin ``/adult`` command).  A regular user must additionally have active
Premium and explicitly opt in through ``/usettings``.  The owner and admins
may use the catalog after the master switch is enabled so operators can still
test adult sources.
"""
from __future__ import annotations


def _setting_bool(value) -> bool:
    """Read a persisted boolean without treating arbitrary strings as true."""
    import config
    reader = getattr(config, "as_bool", None)
    if reader is not None:
        return reader(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return value is True or value == 1


async def adult_allowed(user_id: int) -> bool:
    """Return whether *user_id* may currently search/open adult sources.

    Database failures deliberately fail closed for regular users.  In
    particular, an unavailable database must not turn on an 18+ content gate.
    """
    import config

    try:
        from animedl.core.database import db

        try:
            global_enabled = _setting_bool(await db.get_user_setting(
                0, "allow_adult", getattr(config, "ALLOW_ADULT", False)))
        except Exception:
            # An unreadable persisted master setting is not proof that adult
            # access is enabled.  Fail closed instead of re-enabling it from a
            # stale environment value during a partial database outage.
            return False
        if not global_enabled:
            return False

        if int(user_id) == int(config.OWNER_ID) or await db.is_admin(user_id):
            return True
        if not await db.is_premium(user_id):
            return False
        return _setting_bool(await db.get_user_setting(user_id, "show_nsfw", False))
    except Exception:
        return False
