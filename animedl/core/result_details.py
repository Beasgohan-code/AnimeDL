"""Shared, JSON-safe metadata for anime search results.

Provider adapters return a mixture of dictionaries, dataclasses and small
provider-specific objects.  Both the Telegram rich cards and the web console
need the same bounded, display-safe view of those objects.  This module keeps
that conversion in one place; rendering remains the responsibility of each UI.
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any
from urllib.parse import urlsplit


_TEXT_FIELDS = (
    "id", "title", "source", "site", "provider", "type", "url", "canonical",
    "canonical_url", "link", "cover", "image", "poster", "thumbnail", "thumb",
    "cover_url", "description",
    "status", "year", "author", "site_name", "published", "modified",
    "duration", "season", "seasonYear", "averageScore", "anilist_id",
)
_LIST_FIELDS = ("genres", "keywords")


def as_dict(value: Any) -> dict[str, Any]:
    """Return a shallow dictionary without executing provider code."""
    if isinstance(value, dict):
        return dict(value)
    if is_dataclass(value):
        return asdict(value)
    attributes = getattr(value, "__dict__", None)
    if isinstance(attributes, dict):
        return dict(attributes)
    return {}


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().casefold() in {"1", "true", "yes", "on", "y"}
    return value is True or value == 1


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value)


def _image_text(value: Any) -> str:
    """Extract a scalar image URL from common provider cover shapes."""
    if isinstance(value, dict):
        value = (
            value.get("large") or value.get("medium") or value.get("url")
            or value.get("color") or ""
        )
    return _text(value)


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        values = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        values = value
    else:
        return []
    return [_text(item).strip() for item in values if _text(item).strip()]


def _count(value: Any):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return _text(value)


def _episode(value: Any, index: int) -> dict[str, str]:
    row = as_dict(value)
    if not row and value is not None and not isinstance(value, (dict, list, tuple, set)):
        row = {"title": _text(value)}
    number = row.get("num") or row.get("number") or row.get("ep_number") or index
    normalized = {
        "num": _text(number),
        "title": _text(row.get("title") or f"Episode {number}"),
        "url": _text(row.get("url") or ""),
    }
    thumbnail = _image_text(
        row.get("thumbnail") or row.get("cover") or row.get("image") or ""
    )
    if thumbnail:
        normalized["thumbnail"] = thumbnail
    return normalized


def normalize_result(value: Any, *, include_episodes: bool = True) -> dict[str, Any]:
    """Convert a provider result into the public fields used by both UIs.

    Unknown nested provider objects are deliberately not copied into API
    responses.  Episodes are retained in full for the details endpoint.  The
    search endpoint can request ``include_episodes=False`` to keep its response
    small; Telegram paginates long episode metadata instead of truncating it.
    """
    raw = as_dict(value)
    out: dict[str, Any] = {}
    for field in _TEXT_FIELDS:
        if field in raw and raw[field] is not None:
            out[field] = _text(raw[field])

    out["id"] = out.get("id") or ""
    out["title"] = out.get("title") or out["id"] or "Untitled"
    out["source"] = out.get("source") or out.get("site") or out.get("provider") or "AnimeDL"
    out["type"] = out.get("type") or "ANIME"
    # Accept the common provider/Manhua-Bot spellings while exposing one
    # stable cover field to both Telegram and the web console.
    if not out.get("cover"):
        cover_value = ""
        for key in ("cover", "poster", "thumbnail", "image", "cover_url", "thumb", "coverImage"):
            cover_value = _image_text(raw.get(key))
            if cover_value:
                break
        out["cover"] = cover_value
    out["adult"] = _bool(raw.get("adult"))
    out["catalog"] = _bool(raw.get("catalog"))
    provider = out.get("provider") or (
        out["id"].split(":", 1)[0] if ":" in out["id"] else ""
    )
    if provider:
        out["provider"] = provider

    for field in _LIST_FIELDS:
        values = _strings(raw.get(field))
        if values:
            out[field] = values

    if "rating" in raw and raw["rating"] is not None:
        out["rating"] = raw["rating"] if isinstance(raw["rating"], (int, float)) else _text(raw["rating"])
    elif raw.get("averageScore") is not None:
        out["rating"] = raw["averageScore"]

    episodes = raw.get("episodes")
    if isinstance(episodes, (list, tuple)):
        normalized = [_episode(item, index) for index, item in enumerate(episodes, 1)]
        out["episode_count"] = len(normalized)
        if include_episodes:
            out["episodes"] = normalized
    elif raw.get("episode_count") is not None:
        out["episode_count"] = _count(raw.get("episode_count"))

    return out


def merge_result(row: Any, info: Any = None) -> dict[str, Any]:
    """Merge freshly fetched series metadata over the original search row."""
    merged = as_dict(row)
    for key, value in as_dict(info).items():
        if value is not None and value != "" and value != [] and value != {}:
            merged[key] = value
    return normalize_result(merged)


def safe_http_url(value: Any) -> str:
    """Return only absolute HTTP(S) URLs suitable for links/buttons."""
    raw = _text(value).strip()
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    try:
        parsed = urlsplit(raw)
    except (TypeError, ValueError):
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return raw
