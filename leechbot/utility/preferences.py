"""Persistent leech media preferences.

The leech commands are owner-oriented, while the anime downloader also has
per-user preferences.  Keep the new media settings in the existing Mongo
``user_settings`` collection instead of adding another database or a second
source of truth.  ``BOT.Setting``/``BOT.Options`` remain the runtime mirror so
older task code continues to work.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Mapping

from leechbot.utility.variables import BOT
from config import DEFAULT_UPLOAD_MODE

logger = logging.getLogger(__name__)

STORAGE_KEY = "leech_media_settings"

DEFAULTS = {
    "stream_upload": (
        "document" if str(DEFAULT_UPLOAD_MODE).strip().lower() == "document" else "media"
    ),
    "convert_video": "Yes",
    "convert_quality": "Low",
    "caption": "Regular",
    "split_video": "Split",
    "prefix": "",
    "suffix": "",
    "thumbnail": False,
    "file_picture_mode": "Auto",
    "photo_mode": "Group",
    "video_out": "mp4",
    "metadata_enabled": False,
    "metadata_title": "",
    "metadata_author": "",
    "metadata_caption": "",
    "media_options_enabled": False,
    "auto_delete": False,
    "auto_delete_delay": 30,
    "autorename_template": "",
    "auto_screenshot": False,
    "screenshot_count": 5,
    "screenshot_watermark": "",
    "ytdl_format": "bestvideo+bestaudio/best",
}

# Values are stored in the same representation used by BOT.Setting.  Keeping a
# whitelist is important: the generic user_settings document also contains
# anime preferences and must never be replaced wholesale.
_FIELDS = (
    "stream_upload", "convert_video", "convert_quality", "caption",
    "split_video", "prefix", "suffix", "thumbnail", "file_picture_mode",
    "photo_mode", "video_out", "metadata_enabled", "metadata_title",
    "metadata_author", "metadata_caption", "media_options_enabled",
    "auto_delete", "auto_delete_delay", "autorename_template",
    "auto_screenshot", "screenshot_count", "screenshot_watermark",
    "ytdl_format",
)


def _bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _user_id(target) -> int | None:
    """Get a Telegram user id without requiring a concrete Message class."""
    user = getattr(target, "from_user", None)
    value = getattr(user, "id", None)
    if value is None:
        chat = getattr(target, "chat", None)
        value = getattr(chat, "id", None)
    if value is None and isinstance(target, (int, str)):
        value = target
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _database():
    # Lazy import keeps scraper/tests usable without initializing the bot DB.
    from animedl.core.database import db
    return db


def _normalise(name: str, value: Any) -> Any:
    from media_utils import (
        normalize_output_format, normalize_picture_mode,
    )

    if name in ("metadata_enabled", "thumbnail", "media_options_enabled",
                "auto_delete", "auto_screenshot"):
        return _bool(value)
    if name == "auto_delete_delay":
        try:
            return max(5, min(300, int(value)))
        except (TypeError, ValueError):
            return 30
    if name == "screenshot_count":
        try:
            return max(1, min(20, int(value)))
        except (TypeError, ValueError):
            return 5
    if name == "video_out":
        return normalize_output_format(value)
    if name == "file_picture_mode":
        return normalize_picture_mode(value)
    if name == "stream_upload":
        return "document" if str(value).strip().lower() in {
            "document", "doc", "file", "false", "0",
        } else "media"
    if name == "convert_video":
        return "Yes" if _bool(value, True) else "No"
    if name == "convert_quality":
        return "High" if str(value).strip().lower() in {"high", "true", "1"} else "Low"
    if name == "split_video":
        return "Split" if str(value).strip().lower() not in {"zip", "false", "0", "no"} else "Zip"
    if name == "photo_mode":
        return "Single" if str(value).strip().lower() == "single" else "Group"
    if name == "caption":
        styles = {
            "monospace": "Monospace", "code": "Monospace",
            "regular": "Regular", "p": "Regular",
            "bold": "Bold", "b": "Bold",
            "italic": "Italic", "i": "Italic",
            "underline": "Underlined", "underlined": "Underlined", "u": "Underlined",
        }
        return styles.get(str(value).strip().lower(), "Regular")
    if name in ("prefix", "suffix", "metadata_title", "metadata_author",
                "metadata_caption", "autorename_template", "screenshot_watermark",
                "ytdl_format"):
        return str(value or "")[:500]
    return value


def _sync_options() -> None:
    """Mirror persisted settings into the existing runtime option class."""
    options = BOT.Options
    options.video_out = BOT.Setting.video_out
    options.file_picture_mode = BOT.Setting.file_picture_mode
    options.metadata_enabled = bool(BOT.Setting.metadata_enabled)
    options.metadata_title = BOT.Setting.metadata_title
    options.metadata_author = BOT.Setting.metadata_author
    options.metadata_caption = BOT.Setting.metadata_caption
    options.convert_video = BOT.Setting.convert_video == "Yes"
    options.convert_quality = BOT.Setting.convert_quality == "High"
    options.is_split = BOT.Setting.split_video == "Split"
    options.stream_upload = str(BOT.Setting.stream_upload).lower() != "document"
    styles = {
        "Monospace": "code", "Regular": "p", "Bold": "b",
        "Italic": "i", "Underlined": "u",
    }
    options.caption = styles.get(BOT.Setting.caption, "p")
    options.ytdl_format = BOT.Setting.ytdl_format


_MEDIA_TRIGGER_FIELDS = (
    "video_out", "file_picture_mode", "metadata_enabled", "metadata_title",
    "metadata_author", "metadata_caption", "thumbnail",
)


def media_options_requested(values: Mapping | None) -> bool:
    """Whether a saved document explicitly asks for anime media processing."""
    values = values if isinstance(values, Mapping) else {}
    return any(name in values for name in _MEDIA_TRIGGER_FIELDS) or _bool(
        values.get("media_options_enabled"), False
    )


@contextmanager
def temporary_values(values: Mapping, *, opt_in: bool = False):
    """Apply values for one operation and restore the shared leech settings.

    Anime uploads and owner-oriented leech tasks can overlap in the same
    process.  The converters and picture helpers read ``BOT`` directly, so a
    short-lived scope is necessary without changing those public APIs.  The
    anime upload semaphore keeps this scope serialized; restoration also
    runs on conversion errors and early returns.
    """
    missing = object()
    setting_names = tuple(_FIELDS) + ("media_options_enabled",)
    option_names = (
        "video_out", "file_picture_mode", "metadata_enabled", "metadata_title",
        "metadata_author", "metadata_caption", "convert_video", "convert_quality",
        "is_split", "stream_upload", "caption", "ytdl_format",
    )
    before_setting = {
        name: getattr(BOT.Setting, name, missing) for name in setting_names
    }
    before_options = {
        name: getattr(BOT.Options, name, missing) for name in option_names
    }

    def restore(target, saved):
        for name, value in saved.items():
            if value is missing:
                try:
                    delattr(target, name)
                except AttributeError:
                    pass
            else:
                setattr(target, name, value)

    try:
        for name, value in values.items():
            if name in _FIELDS:
                setattr(BOT.Setting, name, value)
        if opt_in:
            BOT.Setting.media_options_enabled = True
        _sync_options()
        yield
    finally:
        restore(BOT.Setting, before_setting)
        restore(BOT.Options, before_options)


def snapshot() -> dict:
    """Return only persistable values, for change detection in callbacks."""
    return {name: getattr(BOT.Setting, name, None) for name in _FIELDS}


def changed_values(before: Mapping, after: Mapping | None = None) -> dict:
    after = snapshot() if after is None else after
    return {
        name: value for name, value in after.items()
        if name in _FIELDS and before.get(name) != value
    }


def preference_values(user_id: int | None, saved: Mapping | None = None) -> dict:
    """Return defaults merged with a user's saved values, without global state."""
    values = dict(DEFAULTS)
    if isinstance(saved, Mapping):
        values.update({
            name: _normalise(name, saved[name])
            for name in _FIELDS if name in saved
        })
    return values


async def load_preferences(user_id: int | None, *, apply: bool = True,
                           reset: bool = False) -> dict:
    """Load and optionally apply one user's saved media preferences.

    Missing Mongo configuration is deliberately a no-op: existing deployments
    can still use the in-memory settings while they add Mongo later.
    """
    if user_id is None:
        return {}
    try:
        saved = await _database().get_user_setting(int(user_id), STORAGE_KEY, {})
    except Exception as exc:
        logger.info("Could not load media preferences for %s: %s", user_id, exc)
        return {}
    if not isinstance(saved, dict):
        saved = {}
    values = {
        name: _normalise(name, saved[name])
        for name in _FIELDS if name in saved
    }
    if not apply:
        return values
    if reset:
        # Anime uploads are per requester.  Reset first so a user with no
        # saved choices cannot inherit another user's global media settings.
        for name, value in DEFAULTS.items():
            setattr(BOT.Setting, name, value)
        BOT.Setting.media_options_enabled = False
        _sync_options()
    if not values:
        return values
    for name, value in values.items():
        setattr(BOT.Setting, name, value)
    # Explicitly configured media preferences opt the anime path into the
    # shared processing pipeline; untouched installs retain legacy behavior.
    if any(name in values for name in (
        "video_out", "file_picture_mode", "metadata_enabled",
        "metadata_title", "metadata_author", "metadata_caption", "thumbnail",
    )):
        BOT.Setting.media_options_enabled = True
    _sync_options()
    return values


async def save_preferences(user_id: int | None, values: Mapping) -> bool:
    """Merge known values into the user's document and return save status."""
    if user_id is None or not values:
        return False
    clean = {
        name: _normalise(name, value)
        for name, value in values.items() if name in _FIELDS
    }
    if not clean:
        return False
    try:
        database = _database()
        if hasattr(database, "settings") and database.settings is None:
            return False
        current = await database.get_user_setting(int(user_id), STORAGE_KEY, {})
        merged = dict(current) if isinstance(current, dict) else {}
        merged.update(clean)
        await database.set_user_setting(int(user_id), STORAGE_KEY, merged)
    except Exception as exc:
        logger.warning("Could not save media preferences for %s: %s", user_id, exc)
        return False
    return True


GLOBAL_USER_ID = 0


async def persist_changes(target, before: Mapping) -> bool:
    """Persist callback/text-input changes for the requesting Telegram user."""
    return await save_preferences(_user_id(target), changed_values(before))


async def load_for(target, *, apply: bool = True) -> dict:
    # Applying a personal document is a complete runtime snapshot, not a
    # patch over whichever user happened to use the bot previously.
    return await load_preferences(_user_id(target), apply=apply, reset=True)


async def load_global_preferences(*, apply: bool = True, reset: bool = True) -> dict:
    """Load the owner-oriented leech panel's separate global document.

    The global document is often sparse (only changed fields were saved), so
    reset first to avoid retaining a personal or previous runtime value for a
    field that has no global override.
    """
    return await load_preferences(GLOBAL_USER_ID, apply=apply, reset=reset)


async def persist_global_changes(before: Mapping) -> bool:
    """Persist owner-panel changes without writing a personal user document."""
    return await save_preferences(GLOBAL_USER_ID, changed_values(before))
