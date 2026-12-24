# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
Helper functions for file operations, formatting, UI updates, and link handling.
"""

import os
import re
import psutil
import logging
from time import time
from os import path as ospath
from datetime import datetime
from urllib.parse import urlparse
from asyncio import get_running_loop, sleep

from leechbot import app
import uikit
from wzgram import types
from wzgram.errors import BadRequest
from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto

from leechbot.utility.variables import BOT, MSG, BotTimes, Messages, Paths

logger = logging.getLogger(__name__)

# =============================================================================
# Link Detection Patterns
# =============================================================================
LINK_PATTERNS = [
    re.compile(r'https?://[^\s<>\"\']+', re.IGNORECASE),
    re.compile(r'magnet:\?xt=urn:btih:[^\s<>\"\']+', re.IGNORECASE),
]

PIXELDRAIN_PATTERN = re.compile(r'https?://pixeldrain\.com/[^\s]+', re.IGNORECASE)
MEDIAFIRE_PATTERN = re.compile(r'https?://(?:www\.)?mediafire\.com/[^\s]+', re.IGNORECASE)
STREAMTAPE_PATTERN = re.compile(r'https?://(?:www\.)?(?:streamtape|stape)\.[^\s]+', re.IGNORECASE)
M3U8_PATTERN = re.compile(r'https?://[^\s<>\"\']+\.m3u8[^\s<>\"\']*', re.IGNORECASE)
MPD_PATTERN = re.compile(r'https?://[^\s<>\"\']+\.mpd[^\s<>\"\']*', re.IGNORECASE)

# =============================================================================
# Link Validation
# =============================================================================
def isLink(_, client, update):
    """
    Validate if the message contains a valid download link.

    Supports: HTTP/HTTPS URLs, magnet links, local paths.
    """
    if not update.text:
        return False

    text = update.text.strip()

    # Local paths
    if text.startswith("/") and ospath.exists(text.split("\n")[0].strip()):
        return True

    # Magnet links
    if text.startswith("magnet:?xt=urn:btih:"):
        return True

    # HTTP/HTTPS URLs — check first line
    first_line = text.split("\n")[0].strip()
    parsed = urlparse(first_line)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return True

    return False

# =============================================================================
# Link Type Detection
# =============================================================================
def is_google_drive(link: str) -> bool:
    return "drive.google.com" in link

def is_mega(link: str) -> bool:
    return "mega.nz" in link or "mega.co.nz" in link

def is_terabox(link: str) -> bool:
    return "terabox" in link or "1024tera" in link or "teraboxapp" in link

def is_ytdl_link(link: str) -> bool:
    """Check if link is supported by yt-dlp (YouTube, social media, etc.)."""
    lower = link.lower()
    ytdl_domains = [
        # Video platforms
        "youtube.com", "youtu.be", "youtube-nocookie.com",
        "facebook.com", "fb.watch", "fb.com",
        "twitter.com", "x.com",
        "tiktok.com", "vimeo.com", "dailymotion.com",
        "twitch.tv", "kick.com", "rumble.com",
        "reddit.com", "redd.it", "v.redd.it",
        "streamable.com", "gfycat.com", "imgur.com",
        # Music
        "soundcloud.com", "spotify.com", "bandcamp.com",
        "music.youtube.com", "audiomack.com",
        # News / media
        "bilibili.com", "b23.tv", "nicovideo.jp",
        "niconico.com", "odysee.com", "lbry.tv",
        "peertube", "rutube.ru", "vk.com", "vk.ru",
        # Adult (commonly requested)
        "pornhub.com", "xvideos.com", "xnxx.com",
        "xhamster.com", "redtube.com", "youporn.com",
        "spankbang.com", "eporner.com",
        # Other platforms
        "archive.org", "slideshare.net", "mixcloud.com",
        "coub.com", "9gag.com", "ifunny.co",
        "izlesene.com", "southpark.cc.com", "medaltv",
        "tv.youtube.com", "tubitv.com", "crunchyroll.com",
        "funimation.com", "crackle.com",
        # Chinese platforms
        "bilibili.com", "youku.com", "iqiyi.com",
        "acfun.cn", "douyin.com", "kuaishou.com",
    ]
    return any(domain in lower for domain in ytdl_domains)

def is_torrent(link: str) -> bool:
    return "magnet:" in link or ".torrent" in link

def is_pixeldrain(link: str) -> bool:
    return "pixeldrain.com" in link

def is_mediafire(link: str) -> bool:
    return "mediafire.com" in link

def is_streamtape(link: str) -> bool:
    return "streamtape" in link or "stape." in link

def is_hls_stream(link: str) -> bool:
    """Check if link is an HLS/DASH stream (.m3u8 or .mpd)."""
    lower = link.lower()
    return ".m3u8" in lower or ".mpd" in lower

def is_gofile(link: str) -> bool:
    return "gofile.io" in link.lower()

def is_catbox(link: str) -> bool:
    lower = link.lower()
    return "catbox.moe" in lower or "litterbox.moe" in lower

def is_direct_link(link: str) -> bool:
    """Check if link looks like a direct file download (has file extension)."""
    lower = link.lower().split("?")[0].split("#")[0]
    direct_exts = [
        ".mp4", ".mkv", ".avi", ".webm", ".mov", ".flv", ".wmv",
        ".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a",
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2",
        ".iso", ".img", ".dmg",
        ".pdf", ".epub", ".mobi",
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
        ".exe", ".apk", ".deb", ".rpm", ".msi",
        ".torrent",
    ]
    return any(lower.endswith(ext) for ext in direct_exts)

def is_gallery(link: str) -> bool:
    """Check if link is a photo gallery site (Twitter, Pinterest, etc.)."""
    from leechbot.downloader.gallery import is_gallery_link
    return is_gallery_link(link)

def detect_link_type(link: str) -> str:
    """Return a human-readable label for the link type."""
    if is_google_drive(link):
        return "♻️ Google Drive"
    elif is_torrent(link):
        return "🧲 Torrent"
    elif is_gallery(link):
        return "📸 Gallery"
    elif is_hls_stream(link):
        return "📡 HLS/DASH Stream"
    elif is_gofile(link):
        return "📁 GoFile"
    elif is_catbox(link):
        return "📦 Catbox"
    elif is_streamtape(link):
        return "🎬 StreamTape"
    elif is_ytdl_link(link):
        return "📺 Video Link"
    elif is_terabox(link):
        return "🍑 Terabox"
    elif is_mega(link):
        return "💾 Mega"
    elif is_pixeldrain(link):
        return "📁 Pixeldrain"
    elif is_mediafire(link):
        return "📂 Mediafire"
    elif is_direct_link(link):
        return "🔗 Direct Link"
    else:
        return "🌐 Web Link"

# =============================================================================
# Link Extraction from Text
# =============================================================================
def extract_links(text: str) -> list:
    """
    Extract all URLs and magnet links from arbitrary text.

    Useful for forwarded messages that contain multiple links.
    Returns a deduplicated list preserving order.
    """
    links = []
    seen = set()

    for pattern in LINK_PATTERNS:
        for match in pattern.finditer(text):
            url = match.group(0).strip().rstrip(")")
            if url not in seen:
                seen.add(url)
                links.append(url)

    return links

# =============================================================================
# Time Formatting
# =============================================================================
def getTime(seconds: float) -> str:
    """Convert seconds to human-readable duration string."""
    seconds = max(0, int(seconds))
    days = seconds // 86400
    seconds %= 86400
    hours = seconds // 3600
    seconds %= 3600
    minutes = seconds // 60
    seconds %= 60

    if days > 0:
        return f"{days}d {hours}h {minutes}m {seconds}s"
    elif hours > 0:
        return f"{hours}h {minutes}m {seconds}s"
    elif minutes > 0:
        return f"{minutes}m {seconds}s"
    else:
        return f"{seconds}s"

# =============================================================================
# Size Formatting
# =============================================================================
def sizeUnit(size: float) -> str:
    """Convert bytes to human-readable size string."""
    if size <= 0:
        return "0 B"
    units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"]
    i = 0
    while size >= 1024 and i < len(units) - 1:
        size /= 1024
        i += 1
    return f"{size:.2f} {units[i]}"

# =============================================================================
# File Type Detection
# =============================================================================
def fileType(file_path: str) -> str:
    """Detect file type based on extension. Returns: video, audio, photo, document."""
    extensions_dict = {
        # Video
        ".mp4": "video", ".avi": "video", ".mkv": "video",
        ".m2ts": "video", ".mov": "video", ".ts": "video",
        ".m3u8": "video", ".webm": "video", ".mpg": "video",
        ".mpeg": "video", ".mpeg4": "video", ".vob": "video",
        ".m4v": "video", ".flv": "video", ".wmv": "video",
        # Audio
        ".mp3": "audio", ".wav": "audio", ".flac": "audio",
        ".aac": "audio", ".ogg": "audio", ".m4a": "audio",
        ".wma": "audio", ".opus": "audio",
        # Image
        ".jpg": "photo", ".jpeg": "photo", ".png": "photo",
        ".bmp": "photo", ".gif": "photo", ".webp": "photo",
        ".tiff": "photo",
    }
    _, ext = ospath.splitext(file_path)
    return extensions_dict.get(ext.lower(), "document")

# =============================================================================
# Filename Handling
# =============================================================================
def shortFileName(path: str, max_len: int = 60) -> str:
    """Truncate filename to fit Telegram limits while preserving extension."""
    if ospath.isfile(path):
        dir_path, filename = ospath.split(path)
        if len(filename) > max_len:
            basename, ext = ospath.splitext(filename)
            basename = basename[:max_len - len(ext)]
            return ospath.join(dir_path, basename + ext)
        return path
    elif ospath.isdir(path):
        dir_path, dirname = ospath.split(path)
        if len(dirname) > max_len:
            return ospath.join(dir_path, dirname[:max_len])
        return path
    return path[:max_len] if len(path) > max_len else path

# =============================================================================
# Get Total Size of Path
# =============================================================================
def getSize(path: str) -> int:
    """Get total size of file or directory in bytes."""
    if ospath.isfile(path):
        return ospath.getsize(path)
    total_size = 0
    for dirpath, _, filenames in os.walk(path):
        for f in filenames:
            total_size += ospath.getsize(ospath.join(dirpath, f))
    return total_size

# =============================================================================
# Video Extension Fix
# =============================================================================
def videoExtFix(file_path: str) -> str:
    """Return a video path without relabelling its actual container.

    Renaming ``.avi`` to ``.mp4`` only changed the suffix and could produce an
    unplayable upload.  Use :func:`leechbot.utility.converters.videoConverter`
    for container conversion; this compatibility helper deliberately leaves
    the bytes and path untouched.
    """
    return file_path


def get_file_picture_mode() -> str:
    """Return the effective Auto/Custom/Off file-picture preference."""
    from media_utils import normalize_picture_mode

    setting = normalize_picture_mode(getattr(BOT.Setting, "file_picture_mode", "Auto"))
    option = normalize_picture_mode(getattr(BOT.Options, "file_picture_mode", "Auto"))
    # Callbacks keep both values synchronized.  The fallback also makes a
    # direct runtime option change useful to older integrations and tests.
    if setting == "Auto" and option != "Auto":
        return option
    return setting


def custom_thumbnail_path():
    """Return the saved custom image when it is enabled and readable."""
    if get_file_picture_mode() == "Off":
        return None
    if not getattr(BOT.Setting, "thumbnail", False):
        return None
    path = Paths.THMB_PATH
    if not path:
        return None
    try:
        return path if ospath.isfile(path) and ospath.getsize(path) > 0 else None
    except (OSError, TypeError, ValueError):
        return None

# =============================================================================
# Thumbnail Generation
# =============================================================================
def thumbMaintainer(file_path: str, original_name: str = None):
    """Return ``(thumbnail_path, duration)`` for a video upload.

    ``Auto`` uses a saved custom image first, then a downloaded/extracted
    frame.  ``Custom`` uses only the saved image, while ``Off`` returns no
    picture.  Duration probing still happens in Off mode because Telegram uses
    it for the video message even when no thumbnail is supplied.
    """
    import math
    import subprocess

    mode = get_file_picture_mode()
    custom = custom_thumbnail_path()
    duration = 0.0
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", file_path],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            duration = float(result.stdout.strip())
            if not math.isfinite(duration) or duration < 0:
                duration = 0.0
    except Exception:
        duration = 0.0

    if mode == "Off":
        return None, duration
    if custom:
        return custom, duration
    if mode == "Custom":
        return None, duration

    try:
        if ospath.exists(Paths.VIDEO_FRAME):
            os.remove(Paths.VIDEO_FRAME)
        lookup_name = original_name or ospath.basename(file_path)
        fname, _ = ospath.splitext(lookup_name)
        ytdl_thmb = None
        for ext in (".webp", ".jpg", ".png", ".jpeg"):
            candidate = ospath.join(Paths.thumbnail_ytdl, f"{fname}{ext}")
            if ospath.isfile(candidate) and ospath.getsize(candidate) > 0:
                ytdl_thmb = candidate
                break
        if ytdl_thmb:
            converted = convertIMG(ytdl_thmb)
            if converted and ospath.isfile(converted):
                return converted, duration

        mid = max(int(duration / 2), 1)
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(mid), "-i", file_path,
             "-vframes", "1", "-q:v", "2", Paths.VIDEO_FRAME],
            capture_output=True, timeout=15,
        )
        if ospath.isfile(Paths.VIDEO_FRAME) and ospath.getsize(Paths.VIDEO_FRAME) > 0:
            return Paths.VIDEO_FRAME, duration
        if Paths.HERO_IMAGE and ospath.isfile(Paths.HERO_IMAGE):
            return Paths.HERO_IMAGE, duration
    except Exception as exc:
        logger.warning("Thumbnail generation failed: %s", exc)
    return None, duration

# =============================================================================
# Set Thumbnail from User Photo
# =============================================================================
async def setThumbnail(message) -> bool:
    """Save user-sent image as the custom thumbnail."""
    from leechbot.utility.preferences import snapshot as preference_snapshot
    before_preferences = preference_snapshot()
    try:
        thumbnail_dir = ospath.dirname(Paths.THMB_PATH)
        if thumbnail_dir:
            os.makedirs(thumbnail_dir, exist_ok=True)
        if ospath.exists(Paths.THMB_PATH):
            os.remove(Paths.THMB_PATH)

        await message.download(file_name=Paths.THMB_PATH)
        if not ospath.isfile(Paths.THMB_PATH) or ospath.getsize(Paths.THMB_PATH) == 0:
            raise OSError("the uploaded image was empty")

        BOT.Setting.thumbnail = True
        BOT.Setting.media_options_enabled = True
        BOT.Options.file_picture_mode = get_file_picture_mode()
        from leechbot.utility.preferences import persist_global_changes
        await persist_global_changes(before_preferences)

        if BOT.State.task_going and MSG.status_msg:
            await MSG.status_msg.edit_media(
                InputMediaPhoto(Paths.THMB_PATH),
                reply_markup=keyboard()
            )
        return True
    except Exception as e:
        BOT.Setting.thumbnail = False
        logger.error(f"Thumbnail download error: {e}")
        return False

# =============================================================================
# YT-DLP Completion Check
# =============================================================================
def isYtdlComplete() -> bool:
    """Check if all YT-DLP .part/.ytdl files are gone."""
    for _, _, filenames in os.walk(Paths.down_path):
        for f in filenames:
            _, ext = ospath.splitext(f)
            if ext in (".part", ".ytdl"):
                return False
    return True

# =============================================================================
# Image Conversion
# =============================================================================
def convertIMG(image_path: str) -> str:
    """Convert image to JPEG format."""
    try:
        from PIL import Image
        image = Image.open(image_path)
        if image.mode != "RGB":
            image = image.convert("RGB")
        output_path = ospath.splitext(image_path)[0] + ".jpg"
        image.save(output_path, "JPEG")
        os.remove(image_path)
        return output_path
    except Exception as e:
        logger.error(f"Image conversion error: {e}")
        return image_path

# =============================================================================
# System Information Stripper
# =============================================================================
def _strip_sysinfo(text: str) -> str:
    """Strip existing system info block from message text."""
    for separator in ("<b>─── System ───</b>", "<b>📊 System</b>", "<b>📊 System Info (Detailed)</b>"):
        idx = text.find(separator)
        if idx != -1:
            return text[:idx].rstrip()
    return text

# System Information (Basic)
# =============================================================================
def sysINFO() -> str:
    """Get compact system resource usage string."""
    try:
        ram_usage = psutil.Process(os.getpid()).memory_info().rss
        disk_usage = psutil.disk_usage("/")
        cpu_usage = psutil.cpu_percent(interval=0.1)

        return f"""

<b>─── System ───</b>
• 🖥️ <code>{cpu_usage}%</code> · 💾 <code>{sizeUnit(ram_usage)} RAM</code> · 💽 <code>{sizeUnit(disk_usage.free)} free</code>"""
    except Exception:
        return ""

# =============================================================================
# System Information (Detailed)
# =============================================================================
def sysINFO_full() -> str:
    """Detailed system information as a rich key/value table."""
    try:
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        net = psutil.net_io_counters()
        return (
            "\n<b>📊 System</b>"
            + uikit.kv([
                ("🖥️ CPU", uikit.code(f"{psutil.cpu_percent(interval=None):.0f}% · {psutil.cpu_count()} cores")),
                ("💽 RAM", uikit.code(f"{sizeUnit(ram.used)} / {sizeUnit(ram.total)} ({ram.percent}%)")),
                ("💾 Disk", uikit.code(f"{sizeUnit(disk.used)} / {sizeUnit(disk.total)} ({disk.percent}%)")),
                ("🌐 Net", uikit.code(f"↓{sizeUnit(net.bytes_recv)} ↑{sizeUnit(net.bytes_sent)}")),
                ("⏱️ Uptime", uikit.code(getTime(int(time() - psutil.boot_time())))),
            ])
        )
    except Exception:
        return sysINFO()

# =============================================================================
# Download/Upload Statistics Summary
# =============================================================================
def format_stats() -> str:
    """Bot statistics as a rich key/value table."""
    from leechbot.utility.variables import BotStats

    uptime = getTime(int((datetime.now() - BotStats.start_time).total_seconds()))
    return uikit.kv([
        ("📥 Total tasks", uikit.code(BotStats.total_tasks)),
        ("⬇️ Downloaded", uikit.code(sizeUnit(BotStats.total_downloaded))),
        ("⬆️ Uploaded", uikit.code(sizeUnit(BotStats.total_uploaded))),
        ("❌ Failed tasks", uikit.code(BotStats.failed_tasks)),
        ("⏱️ Uptime", uikit.code(uptime)),
    ])

# =============================================================================
# Multipart Archive Handling
# =============================================================================
def multipartArchive(path: str, archive_type: str, remove: bool):
    """Handle multipart archive files. Returns (real_name, total_size)."""
    dirname, filename = ospath.split(path)
    name, _ = ospath.splitext(filename)
    count, size, real_name = 1, 0, name

    if archive_type == "rar":
        name_, _ = ospath.splitext(name)
        real_name = name_
        part_name = f"{name_}.part{count}.rar"
        part_path = ospath.join(dirname, part_name)
        while ospath.exists(part_path):
            if remove:
                os.remove(part_path)
            size += getSize(part_path)
            count += 1
            part_name = f"{name_}.part{count}.rar"
            part_path = ospath.join(dirname, part_name)

    elif archive_type == "7z":
        part_name = f"{name}.{str(count).zfill(3)}"
        part_path = ospath.join(dirname, part_name)
        while ospath.exists(part_path):
            if remove:
                os.remove(part_path)
            size += getSize(part_path)
            count += 1
            part_name = f"{name}.{str(count).zfill(3)}"
            part_path = ospath.join(dirname, part_name)

    elif archive_type == "zip":
        zip_path = ospath.join(dirname, f"{name}.zip")
        if ospath.exists(zip_path):
            if remove:
                os.remove(zip_path)
            size += getSize(zip_path)
        part_name = f"{name}.z{str(count).zfill(2)}"
        part_path = ospath.join(dirname, part_name)
        while ospath.exists(part_path):
            if remove:
                os.remove(part_path)
            size += getSize(part_path)
            count += 1
            part_name = f"{name}.z{str(count).zfill(2)}"
            part_path = ospath.join(dirname, part_name)
        if real_name.endswith(".zip"):
            real_name, _ = ospath.splitext(real_name)

    return real_name, size

# =============================================================================
# Time Check for UI Updates (throttle to every 3 seconds)
# =============================================================================
def isTimeOver() -> bool:
    """Return True if ≥3 seconds have elapsed since last call (rate-limits UI updates)."""
    elapsed = time() - BotTimes.current_time
    if elapsed >= 3:
        BotTimes.current_time = time()
        return True
    return False

# =============================================================================
# Custom Name Application
# =============================================================================
def applyCustomName():
    """Rename downloaded files to the user-specified custom name."""
    if BOT.Options.custom_name and BOT.Mode.type not in ("zip", "undzip"):
        files = os.listdir(Paths.down_path)
        for file_ in files:
            current = ospath.join(Paths.down_path, file_)
            new = ospath.join(Paths.down_path, BOT.Options.custom_name)
            try:
                os.rename(current, new)
            except OSError as e:
                logger.error(f"Rename error: {e}")

# =============================================================================
# Speed and ETA Calculation
# =============================================================================
def speedETA(start_time: datetime, done: int, total: int):
    """Calculate speed, ETA, and percentage from start time and byte counts."""
    percentage = min((done / total) * 100, 100) if total > 0 else 0
    elapsed = max((datetime.now() - start_time).total_seconds(), 0.01)

    if done > 0 and elapsed > 0:
        raw_speed = done / elapsed
        speed = f"{sizeUnit(raw_speed)}/s"
        eta = (total - done) / raw_speed if raw_speed > 0 else 0
    else:
        speed, eta = "N/A", 0

    return speed, eta, percentage

# =============================================================================
# Auto-Delete Aware Message Deleter
# =============================================================================
async def message_deleter(user_msg, bot_msg):
    """Delete messages after auto-delete delay if enabled."""
    if BOT.Setting.auto_delete:
        delay = BOT.Setting.auto_delete_delay
        await sleep(delay)
        try:
            await user_msg.delete()
            await bot_msg.delete()
        except Exception as e:
            logger.debug(f"Auto-delete error (benign): {e}")

# =============================================================================
# Settings Menu
# =============================================================================
async def _dm_copy_flag() -> bool:
    try:
        from animedl.core.database import db as _adb
        return await _adb.get_user_setting(0, "dm_copy", False)
    except Exception:
        return False


async def _adult_catalog_flag() -> bool:
    """Effective global 18+ catalog switch for the settings panel."""
    try:
        import config
        from config import as_bool
        default = as_bool(getattr(config, "ALLOW_ADULT", False))
        try:
            from animedl.core.database import db as _adb
            return as_bool(await _adb.get_user_setting(0, "allow_adult", default))
        except Exception:
            return default
    except Exception:
        return False


async def send_settings(client, message, msg_id: int, is_command: bool):
    """Send or edit the interactive settings menu (rich panel + styled buttons)."""
    on_off = lambda v: ("✅ On" if v else "❌ Off")

    # Anime-engine settings (merged from the Anime repo) — hidden
    # defensively if the anime core/db is unavailable.
    anime = None
    try:
        from animedl.core.database import db as _adb
        from anime_sources.base import SOURCE_NAMES as _SN
        anime = {
            "ongoing": await _adb.get_user_setting(0, "ongoing_enabled", False),
            "mapping": await _adb.get_user_setting(0, "mapping_batch_mode", True),
            "source": _SN.get(
                await _adb.get_user_setting(0, "active_source", "hianime"),
                "animetsu",
            ),
        }
    except Exception:
        anime = None

    adult_on = await _adult_catalog_flag()
    rows = [
        [uikit.btn(
            f"📤 Upload: {BOT.Setting.stream_upload}",
            callback_data="media" if BOT.Options.stream_upload else "document",
            style="primary",
        )],
        [
            uikit.btn("🎬 Video", callback_data="video", style="default"),
            uikit.btn("📝 Caption", callback_data="caption", style="default"),
            uikit.btn("🖼️ Pictures", callback_data="thumb", style="default"),
        ],
        [
            uikit.btn("🏷️ Metadata", callback_data="metadata", style="default"),
            uikit.btn(f"🎬 Output: {str(BOT.Options.video_out).upper()}", callback_data="video", style="default"),
        ],
        [
            uikit.btn("➕ Prefix", callback_data="set-prefix", style="default"),
            uikit.btn("➕ Suffix", callback_data="set-suffix", style="default"),
        ],
        [
            uikit.btn(f"📸 Photos: {BOT.Setting.photo_mode}", callback_data="photo_mode", style="default"),
            uikit.btn(f"⏳ Auto-Del: {on_off(BOT.Setting.auto_delete)}", callback_data="autodelete", style="default"),
        ],
        [uikit.btn(f"📸 Auto-SS: {on_off(BOT.Setting.auto_screenshot)}", callback_data="screenshot", style="default")],
        [
            uikit.btn(f"📨 DM Copy: {on_off(bool(await _dm_copy_flag()))}", callback_data="toggle_dm_copy", style="default"),
            uikit.btn(f"🔞 18+ Catalog: {on_off(adult_on)}", callback_data="toggle_adult_global", style="primary" if adult_on else "default"),
        ],
    ]
    if anime:
        rows += [
            [uikit.btn(
                f"📡 Auto-DL: {'✅ On' if anime['ongoing'] else '❌ Off'}",
                callback_data="toggle_ongoing", style="primary",
            )],
            [
                uikit.btn(
                    f"🔗 Mapping: {'📦 Batch' if anime['mapping'] else '📄 Single'}",
                    callback_data="toggle_mapping_mode", style="default",
                ),
                uikit.btn(f"🌐 Source: {anime['source']}",
                          callback_data="toggle_active_source", style="default"),
            ],
            [uikit.btn("🎬 Video Quality", callback_data="open_fmt", style="default")],
        ]
        rows += [
            [
                uikit.btn("❰ Back", callback_data="start_back", style="link"),
                uikit.btn("🔒 Close", callback_data="close", style="danger"),
            ],
        ]
    else:
        rows += [
            [
                uikit.btn("❰ Back", callback_data="start_back", style="link"),
                uikit.btn("🔒 Close", callback_data="close", style="danger"),
            ],
        ]
    body = (
        uikit.kv([
            ("📤 Upload mode", uikit.code(BOT.Setting.stream_upload)),
            ("✂️ Split", uikit.code(BOT.Setting.split_video)),
            ("🔄 Convert", uikit.code(f"{BOT.Setting.convert_video} ({BOT.Setting.convert_quality})")),
            ("🎬 Output", uikit.code(str(BOT.Options.video_out).upper())),
            ("🏷️ Metadata", uikit.code(on_off(BOT.Setting.metadata_enabled))),
            ("🖼️ File pictures", uikit.code(BOT.Setting.file_picture_mode)),
            ("📝 Caption", uikit.code(BOT.Setting.caption)),
            ("➕ Prefix", uikit.code("set" if BOT.Setting.prefix else "none")),
            ("➕ Suffix", uikit.code("set" if BOT.Setting.suffix else "none")),
            ("🖼️ Thumbnail", uikit.code(on_off(BOT.Setting.thumbnail))),
            ("📸 Photos", uikit.code(BOT.Setting.photo_mode)),
            ("⏳ Auto-delete", uikit.code(f"{BOT.Setting.auto_delete_delay}s" if BOT.Setting.auto_delete else "off")),
            ("📸 Auto-SS", uikit.code(on_off(BOT.Setting.auto_screenshot))),
            ("🔞 18+ catalog", uikit.code(on_off(adult_on))),
        ] + ([
            ("📡 Auto-download", uikit.code(on_off(anime["ongoing"]))),
            ("🔗 Mapping", uikit.code("📦 batch" if anime["mapping"] else "📄 single")),
            ("🌐 Source", uikit.code(anime["source"])),
        ] if anime else []))
        + uikit.buttons(*rows)
        + uikit.footer()
    )
    settings_panel = uikit.panel("⚙️ Settings — anime + leech", body, level=3, with_footer=False)

    try:
        if is_command:
            await uikit.reply(message, settings_panel, client=client)
        else:
            await uikit.edit_where(client, message.chat.id, msg_id, settings_panel)
    except BadRequest as e:
        logger.error(f"Settings menu error: {e}")
    except Exception as e:
        logger.error(f"Settings menu error: {e}")

# =============================================================================
# Status Bar Update
# =============================================================================
async def status_bar(down_msg: str, speed: str, percentage: float, eta: str,
                     done: str, left: str, engine: str):
    """Update the live download/upload status bar message.

    Layout (3.1.42) — professional box-drawing:

        {down_msg}                          ← heading + file name (set by caller)

        ┌───────────────────────────────┐
          ████░░░░  **75.00%**
        ├───────────────────────────────┤
          ⚡  **Speed**      →  `5.2 MB/s`
          ⏳  **ETA**        →  `10s`
          📦  **Processed**  →  `156 / 208 MB`
          ⏱️  **Elapsed**    →  `30s`
        └───────────────────────────────┘

    System info (CPU / RAM / disk / network / uptime) is always
    appended below the progress bar.
    """
    # progress signal for the stall watchdog
    try:
        import reliability
        reliability.watchdog.touch()
    except Exception:
        pass

    elapsed = getTime((datetime.now() - BotTimes.start_time).total_seconds())

    # Publish to the web console — every engine funnels progress through here,
    # so one hook keeps the dashboard's live transfer panel truthful.
    try:
        import console_api
        console_api.set_progress(
            percent=float(percentage),
            speed=speed, eta=eta, downloaded=done, total=left, engine=engine,
            name=Messages.download_name or "",
        )
    except Exception:
        pass

    # ``down_msg`` is the worker's display header.  Use it directly instead of
    # dropping it and rebuilding a potentially different header from globals.
    # Engine names stay in the console hook above, never in this card.
    header = down_msg or _strip_sysinfo(Messages.task_msg + Messages.status_head)
    text = uikit.progress_panel(header, percentage, speed, eta, done, left, engine)
    text += f"\n<b>⏱️ Elapsed:</b> <code>{elapsed}</code>"

    # Append system info
    text += sysINFO_full()
    text = uikit.neutralize_engines(text)

    try:
        if isTimeOver():
            await uikit.edit_where(
                app, MSG.status_msg.chat.id, MSG.status_msg.id,
                text,
                reply_markup=status_keyboard(),
            )
    except BadRequest:
        pass
    except Exception as e:
        logger.debug(f"Status bar update error: {e}")

# =============================================================================
# Keyboards
# =============================================================================
def keyboard():
    """Cancel-only keyboard for simple operations."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")]
    ])

def status_keyboard():
    """Status keyboard with Refresh and Cancel buttons.

    - **🔄 Refresh**: Appends compact system info (CPU / RAM / disk) below
      the progress bar. Useful for quick health checks.
    - **❌ Cancel**: Aborts the current task.
    """
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="sys_refresh"),
            InlineKeyboardButton("❌ Cancel", callback_data="cancel")
        ]
    ])


# Friendly names for the presets, so the picker does not say
# "bestvideo[height<=1080]+bestaudio/best[height<=1080]" at the user.
_FORMAT_LABELS = [
    ("bestvideo+bestaudio/best", "🎬 Best quality"),
    ("best[height<=1080]", "📺 1080p"),
    ("best[height<=720]", "📺 720p"),
    ("best[height<=480]", "📱 480p"),
    ("best[height<=360]", "📱 360p"),
    ("bestaudio", "🎵 Audio only"),
]


def _format_label(fmt: str) -> str:
    """Translate a yt-dlp format string into something readable."""
    text = (fmt or "").strip() or "bestvideo+bestaudio/best"
    if text.lower() in ("worstvideo+worstaudio/worst", "worst"):
        return "🗑️ Smallest file"
    for needle, label in _FORMAT_LABELS:
        if needle in text:
            return label
    return "⚙️ Custom quality"


def format_panel_html() -> str:
    """YT-DLP quality picker as a rich panel (buttons embedded in markup)."""
    current = getattr(BOT.Setting, "ytdl_format", "bestvideo+bestaudio/best")
    rows = [
        [uikit.btn("🎬 Best Quality",
                   callback_data="fmt-bestvideo+bestaudio/best", style="primary")],
        [
            uikit.btn("📺 1080p",
                      callback_data="fmt-bestvideo[height<=1080]+bestaudio/best[height<=1080]"),
            uikit.btn("📺 720p",
                      callback_data="fmt-bestvideo[height<=720]+bestaudio/best[height<=720]"),
        ],
        [
            uikit.btn("📱 480p",
                      callback_data="fmt-bestvideo[height<=480]+bestaudio/best[height<=480]"),
            uikit.btn("📱 360p",
                      callback_data="fmt-bestvideo[height<=360]+bestaudio/best[height<=360]"),
        ],
        [uikit.btn("🎵 Audio Only", callback_data="fmt-bestaudio/best")],
        [
            uikit.btn("MP4 output", callback_data="mp4"),
            uikit.btn("MKV output", callback_data="mkv"),
            uikit.btn("🏷️ Metadata", callback_data="metadata"),
        ],
        [
            uikit.btn("❰ Back", callback_data="settings_menu", style="link"),
            uikit.btn("🔒 Close", callback_data="close", style="danger"),
        ],
    ]
    body = (
        uikit.kv([("📌 Current", uikit.code(_format_label(current)))])
        + uikit.note("Quality used for video downloads. Lower = faster & smaller. Output container and metadata are configured below.")
        + uikit.buttons(*rows)
    )
    return uikit.panel("🎬 Video Quality", body, level=3, with_footer=False)
