import json
import os
import random
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from config import RESPONSE_IMAGES

_DEFAULT_IMAGE = "https://ibb.co/ycDYQP5r"


def get_random_image() -> str:
    """Return a random image URL from the configured list."""
    if RESPONSE_IMAGES:
        return random.choice(RESPONSE_IMAGES)
    return _DEFAULT_IMAGE


def safe_image_url(value, base: str = "") -> str:
    """Return an absolute HTTP(S) image URL, or an empty string.

    Provider markup commonly returns ``//cdn…`` or a root-relative path.  Do
    not pass arbitrary data URLs or local paths to Telegram's image uploader.
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    try:
        has_scheme = bool(urlsplit(raw).scheme)
    except (TypeError, ValueError):
        return ""
    if base and not has_scheme:
        raw = urljoin(base, raw)
    try:
        parsed = urlsplit(raw)
    except (TypeError, ValueError):
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return raw


def _image_suffix(content_type: str, url: str) -> str:
    media_type = str(content_type or "").split(";", 1)[0].strip().lower()
    if media_type in {"image/jpeg", "image/jpg"}:
        return ".jpg"
    if media_type == "image/png":
        return ".png"
    if media_type == "image/webp":
        return ".webp"
    if media_type == "image/gif":
        return ".gif"
    suffix = Path(urlsplit(url).path).suffix.lower()
    return suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".jpg"


def _looks_like_image(data: bytes, content_type: str = "") -> bool:
    """Reject HTML error pages while remaining test/client friendly.

    Pillow is used when available.  Minimal deployments do not always include
    it, so a declared image response with non-empty bytes is accepted as a
    final fallback; Telegram remains the final validator of the upload.
    """
    if not data:
        return False
    try:
        from PIL import Image
        from io import BytesIO
        with Image.open(BytesIO(data)) as image:
            image.verify()
        return True
    except ImportError:
        pass
    except Exception:
        return False
    if data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):
        return True
    return str(content_type or "").lower().startswith("image/")


def _ffmpeg_executable():
    """Locate ffmpeg without making it a required application dependency."""
    try:
        from anime_sources.subtitles import find_ffmpeg
        return find_ffmpeg()
    except Exception:
        return None


def probe_video(filename: str) -> dict:
    """Return Telegram-friendly duration and dimensions, best-effort only."""
    result = {"duration": 0, "width": 0, "height": 0}
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "format=duration:stream=width,height",
                "-of", "json", str(filename),
            ],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if getattr(proc, "returncode", 1) != 0:
            return result
        data = json.loads(proc.stdout or "{}")
        streams = data.get("streams") or []
        stream = streams[0] if streams and isinstance(streams[0], dict) else {}
        duration = data.get("format", {}).get("duration")
        if duration is None:
            duration = stream.get("duration")
        result["duration"] = max(0, int(float(duration or 0)))
        result["width"] = max(0, int(stream.get("width") or 0))
        result["height"] = max(0, int(stream.get("height") or 0))
    except (OSError, ValueError, TypeError, json.JSONDecodeError, subprocess.SubprocessError):
        pass
    except Exception:
        # A malformed vendor build of ffprobe must not block the upload.
        pass
    return result


def extract_video_frame(filename: str, *, duration: float = 0) -> str | None:
    """Extract a representative JPEG frame to a unique temporary file.

    A seek near ten percent avoids most black intros, but short clips and
    unusual stream timestamps get a second attempt from the first frame.
    Unlike a shared ``VIDEO_FRAME`` path this is safe for concurrent uploads.
    """
    executable = _ffmpeg_executable()
    if not executable or not os.path.isfile(filename):
        return None
    fd, output = tempfile.mkstemp(prefix="anime-frame-", suffix=".jpg")
    os.close(fd)
    os.unlink(output)

    def grab(seek=None):
        command = [executable, "-y", "-loglevel", "error"]
        if seek and seek > 0:
            command.extend(["-ss", f"{seek:.2f}"])
        command.extend([
            "-i", str(filename), "-vframes", "1", "-vf", "scale=320:-2",
            "-q:v", "2", output,
        ])
        try:
            proc = subprocess.run(
                command, capture_output=True, text=True, timeout=20, check=False,
            )
            return (
                getattr(proc, "returncode", 1) == 0
                and os.path.isfile(output) and os.path.getsize(output) > 0
            )
        except Exception:
            return False

    try:
        seek = None
        if duration and float(duration) > 2:
            seek = min(max(float(duration) * 0.1, 1.0), max(float(duration) - 1.0, 1.0))
        if grab(seek) or grab(None):
            return output
    except (OSError, ValueError, TypeError):
        pass
    try:
        os.unlink(output)
    except OSError:
        pass
    return None


def download_image(url: str, *, base: str = "", timeout: float = 12,
                   max_bytes: int = 8 * 1024 * 1024) -> str | None:
    """Download one provider poster to a temporary local image.

    This is deliberately best-effort: a broken CDN must not make an otherwise
    valid episode unsendable.  The caller falls back to a video frame or no
    thumbnail when this returns ``None``.
    """
    source = safe_image_url(url, base=base)
    if not source:
        return None
    temporary = None
    try:
        response = requests.get(
            source,
            headers={"User-Agent": "AnimeDL/1.0", "Accept": "image/*,*/*;q=0.8"},
            timeout=(5, timeout),
        )
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        data = response.content
        if len(data) > max_bytes or not _looks_like_image(data, content_type):
            return None
        suffix = _image_suffix(content_type, source)
        fd, temporary = tempfile.mkstemp(prefix="anime-thumb-", suffix=suffix)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        return temporary
    except (OSError, ValueError, requests.RequestException):
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return None
    except Exception:
        # Network libraries can raise implementation-specific exceptions on
        # malformed redirects or TLS responses.  Keep upload recovery quiet.
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        return None
