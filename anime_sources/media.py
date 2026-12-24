"""Normalised media options for one episode, built only from provider data.

``normalize`` turns whatever a provider's ``resolve()`` returned (ResolvedEpisode
objects, Stream dataclasses, plain dicts, or bare URL strings) into one
``MediaOptions`` value.  Nothing is invented:

* qualities are only the numeric heights (and ``auto``) that a stream reports;
* audio labels are only the ``audio`` values streams report, shown as
  ``Sub``/``Dub`` when the provider gives only those two kinds;
* subtitle tracks are only URLs the provider returned, with the label the
  provider gave (or a neutral ``Track N``) and a format inferred from the URL.

Media URLs stay inside this object and the in-memory session; they are never
placed in Telegram callback data.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from urllib.parse import urlparse

_HEIGHT_RE = re.compile(r"^(\d{3,4})p?$")
_SUB_FORMATS = (".vtt", ".srt", ".ass", ".ssa")


class MediaUnavailable(Exception):
    """The provider could not give usable media options for an episode."""


@dataclass(frozen=True)
class SubtitleTrack:
    url: str
    label: str
    fmt: str = ""


@dataclass(frozen=True)
class MediaOptions:
    provider_id: str
    qualities: tuple = ()          # numeric heights as strings, ascending
    has_auto: bool = False          # provider exposed an "auto" stream
    audio: tuple = ()               # audio labels exactly as provider reported
    subtitles: tuple = field(default=())  # tuple[SubtitleTrack]
    stream_count: int = 0

    @property
    def is_empty(self) -> bool:
        return not (self.qualities or self.has_auto)


def _get(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def canonical_quality(value):
    """``'720p'``/``720``/``'720'`` → ``'720'``; ``4k`` → ``'2160'``.

    Returns ``'auto'`` for auto/empty values and ``None`` for anything that is
    not a recognisable resolution (such labels are dropped, not guessed).
    """
    label = str(value if value is not None else "").strip().lower()
    if label in ("", "auto"):
        return "auto"
    if label in ("4k", "uhd"):
        return "2160"
    match = _HEIGHT_RE.match(label)
    return match.group(1) if match else None


def _http_url(value) -> str:
    text = str(value or "").strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    return text if parsed.scheme in ("http", "https") and parsed.netloc else ""


def _subtitle_format(url: str) -> str:
    path = urlparse(url).path.lower()
    for ext in _SUB_FORMATS:
        if path.endswith(ext):
            return ext.lstrip(".")
    return ""


def _subtitle_tracks(raw_items) -> list:
    tracks, seen = [], set()
    for index, item in enumerate(raw_items or [], start=1):
        if isinstance(item, dict):
            url = _http_url(item.get("url"))
            label = str(item.get("label") or item.get("lang") or item.get("language") or "").strip()
            fmt = str(item.get("format") or item.get("ext") or "").strip().lower()
        elif isinstance(item, str):
            url, label, fmt = _http_url(item), "", ""
        else:
            url = _http_url(getattr(item, "url", ""))
            label = str(getattr(item, "label", "") or "").strip()
            fmt = str(getattr(item, "format", "") or "").strip().lower()
        if not url or url in seen:
            continue
        seen.add(url)
        tracks.append(SubtitleTrack(
            url=url,
            label=label or f"Track {index}",
            fmt=fmt or _subtitle_format(url),
        ))
    return tracks


def normalize(resolved, provider_id: str) -> MediaOptions:
    """Build ``MediaOptions`` from one provider response.  Never raises."""
    if resolved is None:
        return MediaOptions(provider_id=provider_id)

    heights, has_auto, audio_labels = set(), False, []
    usable = 0
    for stream in (_get(resolved, "streams", None) or []):
        if isinstance(stream, str):
            url, quality, audio = stream, "auto", None
        else:
            url = _get(stream, "url", "")
            quality = _get(stream, "quality", "auto")
            audio = _get(stream, "audio", None)
        if not _http_url(url):
            continue
        usable += 1
        canon = canonical_quality(quality)
        if canon == "auto":
            has_auto = True
        elif canon is not None:
            heights.add(canon)
        label = str(audio or "").strip().lower()
        if label and label not in audio_labels:
            audio_labels.append(label)

    subtitles = _subtitle_tracks(_get(resolved, "subtitles", None) or [])
    if not subtitles:
        for stream in (_get(resolved, "streams", None) or []):
            subtitles = _subtitle_tracks(_get(stream, "subtitles", None) or [])
            if subtitles:
                break

    return MediaOptions(
        provider_id=provider_id,
        qualities=tuple(sorted(heights, key=int)),
        has_auto=has_auto,
        audio=tuple(audio_labels),
        subtitles=tuple(subtitles),
        stream_count=usable,
    )


def audio_label(value: str) -> str:
    """Fallback labels only: ``sub`` → ``Sub``, ``dub`` → ``Dub``.

    Any other value is shown exactly as the provider wrote it.
    """
    text = str(value or "").strip()
    lowered = text.lower()
    if lowered == "sub":
        return "Sub"
    if lowered == "dub":
        return "Dub"
    return text


def filter_streams_by_audio(streams, audio):
    """Return ``(streams, matched)``.

    With no preference the input is returned unchanged.  With a preference, only
    matching streams are kept.  If none match, ``matched`` is False and the
    caller must report that instead of silently using another track.
    """
    if not audio:
        return list(streams), True
    wanted = str(audio).strip().lower()
    kept = [s for s in streams if str(_get(s, "audio", "") or "").strip().lower() == wanted]
    return kept, bool(kept)


def _url_and_label(item, index: int):
    if isinstance(item, dict):
        url = _http_url(item.get("url"))
        label = str(item.get("label") or item.get("lang") or item.get("language") or "").strip()
    elif isinstance(item, str):
        url, label = _http_url(item), ""
    else:
        url = _http_url(getattr(item, "url", ""))
        label = str(getattr(item, "label", "") or "").strip()
    return url, (label or f"Track {index}")


def subtitle_pairs(resolved_subtitles, chosen_urls=None) -> list:
    """``(url, label)`` for each subtitle track the source returned.

    ``chosen_urls is None`` → every track.  A list → only those tracks, in the
    order chosen.  An empty list → none.  Labels come from the source when it
    gives one; otherwise they are ``Track N`` (no language is invented).
    """
    available = {}
    for index, item in enumerate(resolved_subtitles or [], start=1):
        url, label = _url_and_label(item, index)
        if url and url not in available:
            available[url] = label
    if chosen_urls is None:
        return list(available.items())
    return [(url, available[url]) for url in chosen_urls if url in available]


def select_subtitle_urls(resolved_subtitles, chosen_urls):
    """Keep only chosen subtitle URLs that the provider actually returned.

    ``chosen_urls is None`` means "no preference" and returns ``None`` so the
    downloader keeps its existing behaviour.  An empty list means "no subtitles".
    """
    if chosen_urls is None:
        return None
    available = []
    for item in resolved_subtitles or []:
        if isinstance(item, dict):
            url = _http_url(item.get("url"))
        elif isinstance(item, str):
            url = _http_url(item)
        else:
            url = _http_url(getattr(item, "url", ""))
        if url:
            available.append(url)
    return [url for url in chosen_urls if url in available]


class _KeyLock:
    """A per-key lock with a reference count, so the table stays small."""
    __slots__ = ("lock", "refs")

    def __init__(self):
        self.lock = threading.Lock()
        self.refs = 0


_KEY_LOCKS: dict = {}
_KEY_LOCKS_GUARD = threading.Lock()


class _key_guard:
    """Serialise resolves of one cache key (single flight).

    Two taps on the same episode at the same moment used to call the provider
    twice.  The second caller now waits, then reads the cache entry the first
    one stored.  A failed first attempt is not cached, so the second caller
    simply tries again.
    """

    def __init__(self, key):
        self.key = key

    def __enter__(self):
        with _KEY_LOCKS_GUARD:
            entry = _KEY_LOCKS.get(self.key)
            if entry is None:
                entry = _KEY_LOCKS[self.key] = _KeyLock()
            entry.refs += 1
            self.entry = entry
        self.entry.lock.acquire()
        return self

    def __exit__(self, *exc):
        self.entry.lock.release()
        with _KEY_LOCKS_GUARD:
            self.entry.refs -= 1
            if self.entry.refs <= 0 and _KEY_LOCKS.get(self.key) is self.entry:
                del _KEY_LOCKS[self.key]
        return False


def resolve_media_options(provider_id: str, url: str, *, provider=None, cached=None) -> MediaOptions:
    """Resolve one episode through its provider and normalise the result.

    Uses the same cache key as the download path (``res:<provider>:<url>``), so
    a quality tap followed by a download costs one provider call.  Empty and
    failed responses are not cached by ``cached_streams``.  Raises
    ``MediaUnavailable`` with a short reason when nothing usable came back.
    """
    if cached is None:
        from anime_sources.base import cached_streams as cached
    if provider is None:
        from anime_sources import get_provider
        try:
            provider = get_provider(provider_id)
        except Exception as exc:  # unknown or disabled provider
            raise MediaUnavailable(f"source unavailable: {exc}") from exc
    key = f"res:{provider_id}:{url}"
    try:
        with _key_guard(key):
            resolved = cached(key, provider.resolve, url)
    except Exception as exc:
        raise MediaUnavailable(f"{type(exc).__name__}: {exc}") from exc

    options = normalize(resolved, provider_id)
    if options.is_empty:
        raise MediaUnavailable("the source returned no usable video streams")
    return options
