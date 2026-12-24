from pathlib import Path
import base64
import re

def chunk_list(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]

def is_video_file(filename):
    suffix = Path(filename).suffix.lower()
    # Keep this aligned with leechbot.utility.helper.fileType: transport
    # streams and other common containers must reach the same remux/upload
    # pipeline instead of being mistaken for ordinary documents.
    return suffix in {
        '.mp4', '.mkv', '.webm', '.m4v', '.avi', '.mov', '.ts', '.m2ts',
        '.flv', '.wmv', '.mpg', '.mpeg', '.mpeg4', '.vob', '.ogv',
    }

def encode_data(data: str) -> str:
    """Encode string data to base64."""
    return base64.urlsafe_b64encode(data.encode('utf-8')).decode('utf-8').rstrip('=')

def decode_data(encoded: str) -> str:
    """Decode base64 encoded data."""
    padding = '=' * (4 - len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode('utf-8')).decode('utf-8')


# ---------------------------------------------------------------------------
#  Quality ordering & episode ranges (single source of truth)
# ---------------------------------------------------------------------------
# These were duplicated as a literal dict in two callback modules, and the dict
# was missing "480" — so 480p fell into the "unknown" bucket (99) and was
# tried LAST, after 1080p. Quality order should always be low -> high, with
# "auto" last so the explicit picks win.
_QUALITY_RANK = {
    "144": 1, "240": 2, "360": 3, "480": 4, "540": 5,
    "720": 6, "1080": 7, "1440": 8, "2160": 9, "4k": 10,
}


def quality_sort_key(quality: str) -> tuple:
    """Ordering key: known resolutions ascending, then 'auto', then unknowns.

    A plain dict lookup put every unlisted value in one bucket, which both
    mis-ordered 480p and made the order depend on chance for anything new.
    """
    q = str(quality or "").strip().lower().replace("p", "")
    if q in _QUALITY_RANK:
        return (0, _QUALITY_RANK[q], q)
    if q in ("auto", "best", ""):
        return (1, 0, q)
    # unknown tags: keep them after the known ones but in a stable order
    return (2, 0, q)


def _quality_identity(quality: str) -> str:
    """Canonical identity for a quality label, so 720 and 720p are one entry."""
    q = str(quality or "").strip().lower()
    if q.endswith("p"):
        q = q[:-1]
    q = q.strip()
    # "4k" and "2160" name the same thing
    return {"4k": "2160", "uhd": "2160"}.get(q, q)


def sort_qualities(qualities) -> list:
    """Deduplicated, deterministic low->high ordering of quality labels."""
    seen, out = set(), []
    for q in qualities or []:
        key = _quality_identity(q)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(q)
    return sorted(out, key=quality_sort_key)


def parse_episode_range(text: str, total: int = None):
    """Parse 'start-end' into (start, end) or raise ValueError with a reason.

    The old check was only `start > end`, so '1-9999' on a 12-episode show was
    accepted and the bot then walked thousands of nonexistent episodes,
    hammering the source and spamming the status card.
    """
    import re as _re

    match = _re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", str(text or ""))
    if not match:
        raise ValueError("send a range like 1-12")
    start, end = int(match.group(1)), int(match.group(2))
    if start < 1:
        raise ValueError("episodes start at 1")
    if start > end:
        raise ValueError("the first episode cannot be higher than the last")
    if total:
        if start > total:
            raise ValueError(f"this anime has only {int(total)} episode(s)")
        end = min(end, int(total))
    if end - start + 1 > 200:
        raise ValueError("that range is too large — download 200 episodes at most")
    return start, end
