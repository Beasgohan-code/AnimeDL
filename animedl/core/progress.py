"""Shared downloader progress parsing and display helpers.

The stream downloader and the legacy scrapers receive different output from
N_m3u8DL-RE.  Keeping the parser here prevents those paths from disagreeing
about speeds, byte totals, and segment counts.
"""
from __future__ import annotations

import math
import re


_ANSI_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_NUMBER = r"\d+(?:\.\d+)?"
_SIZE_VALUE = rf"{_NUMBER}\s*(?:[KMGT]?i?B)"
_SPEED_RE = re.compile(
    rf"(?P<value>{_NUMBER})\s*(?P<unit>[KMGT]?i?B)\s*(?:/s|/sec|ps|s|sec)\b",
    re.I,
)
_SIZE_RE = re.compile(
    rf"(?P<done>{_SIZE_VALUE})\s*/\s*(?P<total>{_SIZE_VALUE})", re.I
)
_SEGMENT_RE = re.compile(r"(?<![\d.])(\d+)\s*/\s*(\d+)(?![\d.])")
_PERCENT_RE = re.compile(rf"({_NUMBER})\s*%")
_UNIT_FACTORS = {
    "B": 1,
    "KB": 1024,
    "MB": 1024 ** 2,
    "GB": 1024 ** 3,
    "TB": 1024 ** 4,
}


def _unit(value: str) -> str:
    return str(value or "").upper().replace("I", "")


def _find_speed(text):
    """Find byte-speed notation, not a stream's Kbps/Mbps bitrate."""
    for match in _SPEED_RE.finditer(str(text or "")):
        # ``MBps`` is byte-per-second notation; ``Mbps``/``Kbps`` is bitrate.
        if re.search(r"[KMGTkmgt]bps\b", match.group(0)):
            continue
        return match
    return None


def normalize_speed(value) -> str:
    """Return a speed in the ``MB/s``-style notation used by the UI."""
    match = _find_speed(value)
    if not match:
        return str(value or "0 MB/s").strip() or "0 MB/s"
    unit = _unit(match.group("unit"))
    return f"{match.group('value')} {unit}/s"


def parse_progress_line(line: str) -> dict | None:
    """Parse one downloader status line, or return ``None``.

    Both byte-based output (``12.5MB/100MB``) and segment-based output
    (``12/100``) are supported.  The speed is looked up after the percentage
    first because bitrate information earlier in a line is not download speed.
    Returned payload fields intentionally retain the existing queue contract.
    """
    text = _ANSI_RE.sub("", str(line or "")).strip()
    percent = _PERCENT_RE.search(text)
    if not percent:
        return None

    tail = _PERCENT_RE.split(text)[-1]
    speed_match = _find_speed(tail) or _find_speed(text)
    sizes = _SIZE_RE.search(text)
    if sizes:
        downloaded = re.sub(r"\s+", "", sizes.group("done"))
        total = re.sub(r"\s+", "", sizes.group("total"))
    else:
        segments = _SEGMENT_RE.search(text)
        if segments:
            downloaded = f"{segments.group(1)} seg"
            total = f"{segments.group(2)} seg"
        else:
            downloaded = total = "0 MB"

    return {
        "percent": f"{percent.group(1)}%",
        "speed": normalize_speed(speed_match.group(0)) if speed_match else "0 MB/s",
        "downloaded": downloaded,
        "total": total,
    }


def _bytes(value, *, per_second: bool = False) -> float | None:
    """Convert a display size/speed to bytes (or bytes per second)."""
    if per_second and re.search(r"[KMGTkmgt]bps\b", str(value or "")):
        return None
    match = re.search(
        rf"(?P<value>{_NUMBER})\s*(?P<unit>[KMGT]?i?B)\s*(?:/s|/sec|ps|s|sec)?\b",
        str(value or ""), re.I,
    )
    if not match:
        return None
    factor = _UNIT_FACTORS.get(_unit(match.group("unit")))
    if factor is None:
        return None
    number = float(match.group("value")) * factor
    if per_second and not re.search(r"(?:/s|/sec|ps|s|sec)\b", str(value or ""), re.I):
        return None
    return number if math.isfinite(number) else None


def format_eta(speed, downloaded, total) -> str:
    """Return a compact ETA when the progress values contain enough data."""
    speed_bytes = _bytes(speed, per_second=True)
    done_bytes = _bytes(downloaded)
    total_bytes = _bytes(total)
    if not speed_bytes or speed_bytes <= 0 or done_bytes is None or total_bytes is None:
        return ""
    remaining = max(0.0, total_bytes - done_bytes)
    if remaining <= 0:
        return ""
    seconds = max(1, int(remaining / speed_bytes))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"


__all__ = ["format_eta", "normalize_speed", "parse_progress_line"]
