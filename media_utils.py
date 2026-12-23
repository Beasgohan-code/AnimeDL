"""Small, side-effect-free helpers shared by the anime and leech upload paths.

The Telegram bots in this repository have two delivery pipelines.  Keeping the
media formatting here (rather than in either Telegram module) makes the
metadata and output-format behaviour identical without importing the bot
application during scraper or test startup.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Mapping

logger = logging.getLogger(__name__)

OUTPUT_FORMATS = ("mp4", "mkv")
PICTURE_MODES = ("Auto", "Custom", "Off")


def normalize_output_format(value) -> str:
    """Return a safe Telegram output container (``mp4`` or ``mkv``)."""
    value = str(value or "mp4").strip().lower().lstrip(".")
    return value if value in OUTPUT_FORMATS else "mp4"


def normalize_picture_mode(value) -> str:
    """Return ``Auto``, ``Custom`` or ``Off`` for file-picture settings."""
    value = str(value or "Auto").strip().lower()
    if value in ("custom", "manual"):
        return "Custom"
    if value in ("off", "none", "disabled", "false", "0"):
        return "Off"
    return "Auto"


def _safe_values(values: Mapping) -> dict:
    return {str(key): str(value or "") for key, value in values.items()}


def render_template(template, *, title="", filename="", episode="", author="", **extra) -> str:
    """Render a small, safe set of metadata placeholders.

    Unknown placeholders are removed instead of leaking a Python formatting
    error into a download task.  Newlines are retained because captions often
    intentionally use them; NUL characters are not useful in Telegram or
    media metadata and are removed.
    """
    values = _safe_values({
        "title": title,
        "filename": filename,
        "name": title or filename,
        "episode": episode,
        "author": author,
        **extra,
    })

    class _Values(dict):
        def __missing__(self, key):
            return ""

    try:
        rendered = str(template or "").format_map(_Values(values))
    except (ValueError, AttributeError):
        rendered = str(template or "")
    return rendered.replace("\x00", "").strip()


def metadata_values(*, title="", author="", caption="", filename="") -> dict:
    """Build the three metadata fields understood by MP4 and Matroska."""
    filename = str(filename or "")
    stem = Path(filename).stem if filename else ""
    title = str(title or "").strip() or stem
    return {
        "title": title,
        "artist": str(author or "").strip(),
        "comment": str(caption or "").strip(),
    }


def build_metadata_command(input_path, output_path, *, title="", author="", caption="", filename="") -> list:
    """Build an argument-vector ffmpeg remux command.

    Streams are copied: adding title/author/caption metadata should not force
    a second video encode.  ``-map_metadata 0`` retains unrelated existing
    metadata while the explicitly supplied fields replace their values.
    """
    fields = metadata_values(title=title, author=author, caption=caption, filename=filename)
    command = [
        "ffmpeg", "-y", "-i", str(input_path),
        "-map", "0", "-map_metadata", "0", "-c", "copy",
    ]
    for key, value in fields.items():
        if value:
            command.extend(["-metadata", f"{key}={value}"])
    command.append(str(output_path))
    return command


def embed_metadata(input_path, *, title="", author="", caption="", filename="", output_path=None,
                   timeout=120, runner=None) -> str:
    """Embed metadata without re-encoding and return the usable file path.

    The operation is atomic from the caller's perspective: a temporary file is
    removed on failure and the original is left untouched.  Optional metadata
    is deliberately best-effort; an unavailable processor must not discard an
    otherwise valid download.
    """
    source = Path(input_path)
    if not source.exists() or source.stat().st_size == 0:
        return str(source)
    target = Path(output_path) if output_path else source
    if target == source and not any((title, author, caption)) and not filename:
        return str(source)

    fields = metadata_values(title=title, author=author, caption=caption, filename=filename)
    if not any(fields.values()):
        return str(source)

    # A sibling temporary file keeps the final extension intact so ffmpeg can
    # select the correct muxer.  uuid avoids collisions between concurrent
    # episode uploads.
    temporary = target.with_name(f".{target.stem}.metadata-{uuid.uuid4().hex}{target.suffix}")
    command = build_metadata_command(
        source, temporary, title=title, author=author, caption=caption, filename=filename,
    )
    run = runner or subprocess.run
    try:
        result = run(command, capture_output=True, text=True, timeout=timeout, check=False)
        returncode = getattr(result, "returncode", 1)
        if returncode != 0 or not temporary.exists() or temporary.stat().st_size == 0:
            detail = getattr(result, "stderr", "") or ""
            logger.warning("Metadata remux failed for %s: %s", source, str(detail)[-300:])
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            return str(source)

        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, target)
        return str(target)
    except Exception as exc:
        # A missing binary, timeout, or a provider-specific muxer failure must
        # not turn an optional metadata preference into a lost download.
        logger.warning("Metadata remux unavailable for %s: %s", source, exc)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return str(source)


def upload_caption(*, filename, title="", prefix="", suffix="", template="", author="") -> str:
    """Return plain caption text with optional metadata-template support."""
    filename = str(filename or "")
    title = str(title or "") or filename
    if template:
        return render_template(
            template, title=title, filename=filename, author=author,
        ) or " ".join(part for part in (str(prefix or ""), title, str(suffix or "")) if part).strip()
    return " ".join(part for part in (str(prefix or ""), title, str(suffix or "")) if part).strip()


def clean_display_metadata(value, limit=500) -> str:
    """Bound a value before it is placed in a settings or metadata field."""
    text = re.sub(r"\s+", " ", str(value or "")).strip().replace("\x00", "")
    return text[:limit]
