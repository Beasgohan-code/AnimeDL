# ============================================================================
#  AnimeDL — Unified Configuration
# ============================================================================
#  Single configuration module for the merged bot:
#    • anime downloader core  (animedl/)
#    • leech engine           (leechbot/)
#
#  All settings come from environment variables (or a .env file) with sane
#  defaults. Required variables are validated at startup by main.py.
#
#  License: GPL-3.0 (anime core) — see LICENSE
#           MIT (leech core)     — see LICENSES/LeechBot-LICENSE
# ============================================================================

import os
import logging
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ============================================================================
# Typed environment readers
# ============================================================================
# A typo in a numeric env var used to crash import with a bare
# "ValueError: invalid literal for int()" and no indication of WHICH variable
# was wrong. These report the variable name and the offending value, then fall
# back to the documented default so the bot still starts.
class ConfigValueError(RuntimeError):
    """Collected configuration problems, reported once at startup."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


PROBLEMS: list[str] = []


def _env_int(name: str, default: int, minimum: int = None,
             maximum: int = None) -> int:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        PROBLEMS.append(
            f"{name}={raw!r} is not a whole number — using default {default}")
        logger.warning("%s=%r is not a whole number — using default %s",
                       name, raw, default)
        return default
    if minimum is not None and value < minimum:
        PROBLEMS.append(
            f"{name}={value} is below the minimum {minimum} — clamped")
        logger.warning("%s=%s is below the minimum %s — clamped",
                       name, value, minimum)
        return minimum
    if maximum is not None and value > maximum:
        PROBLEMS.append(
            f"{name}={value} is above the maximum {maximum} — clamped")
        logger.warning("%s=%s is above the maximum %s — clamped",
                       name, value, maximum)
        return maximum
    return value


def _env_float(name: str, default: float, minimum: float = None) -> float:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        PROBLEMS.append(
            f"{name}={raw!r} is not a number — using default {default}")
        logger.warning("%s=%r is not a number — using default %s",
                       name, raw, default)
        return default
    if minimum is not None and value < minimum:
        PROBLEMS.append(f"{name}={value} is below the minimum {minimum} — clamped")
        return minimum
    return value


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return default
    value = str(raw).strip().lower()
    if value in ("1", "true", "yes", "on", "y", "t"):
        return True
    if value in ("0", "false", "no", "off", "n", "f"):
        return False
    PROBLEMS.append(
        f"{name}={raw!r} is not a boolean (use true/false) — using {default}")
    logger.warning("%s=%r is not a boolean — using %s", name, raw, default)
    return default


def _env_str(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    return default if raw is None else str(raw).strip()


def as_bool(value) -> bool:
    """Strictly read a stored boolean, failing closed for unknown values."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return value is True or value == 1


# ============================================================================
# Version
# ============================================================================
VERSION = os.getenv("VERSION", "7.21.0")
BUILD_DATE = os.getenv("BUILD_DATE", "2026-10-11")
BOT_REPO = os.getenv("BOT_REPO", "https://github.com/Beasgohan-code/AnimeDL")

# ============================================================================
# Telegram credentials (required)
# ============================================================================
API_ID = _env_int("API_ID", 0, minimum=0)
API_HASH = os.getenv("API_HASH", "")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")

# Owner's Telegram user ID (numeric). Required.
try:
    OWNER_ID = _env_int("OWNER_ID", 0, minimum=0)
except ValueError:
    OWNER_ID = 0

# Where leech uploads go. Falls back to MAIN_CHANNEL when unset.
# A bare 10-digit id is auto-expanded to the -100… supergroup form.
DUMP_ID = _env_int("DUMP_ID", 0)
if DUMP_ID and len(str(abs(DUMP_ID))) == 10 and not str(DUMP_ID).startswith("-100"):
    DUMP_ID = int(f"-100{DUMP_ID}")

# ============================================================================
# Branding / support
# ============================================================================
# Shown on the "banned" screen and in leech help panels. Set to your
# support channel/username link, e.g. https://t.me/YourChannel
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip()
# Username shown in force-subscription error messages. Keep this separate from
# SUPPORT_CONTACT, which is used as a URL by support buttons.
DEVELOPER_CONTACT = os.getenv("DEVELOPER_CONTACT", "@Godgohan").strip()


def support_url() -> str:
    """A usable support link, or "" when none is configured.

    Telegram rejects the WHOLE message (Button_url_invalid) when any url button
    has an empty URL, so callers must build url buttons only from this.
    Falls back to the bot's own t.me link when SUPPORT_CONTACT is unset.
    """
    if SUPPORT_CONTACT:
        return SUPPORT_CONTACT
    if BOT_USERNAME:
        return f"https://t.me/{BOT_USERNAME.lstrip('@')}"
    return ""


def channel_url() -> str:
    """Channel link for 'updates' buttons, or "" when unconfigured."""
    raw = (MAIN_CHANNEL or "").strip()
    if not raw:
        return ""
    if raw.startswith("http"):
        return raw
    if raw.startswith("@"):
        return f"https://t.me/{raw.lstrip('@')}"
    # numeric -100… ids cannot be turned into a public link
    if raw.lstrip("-").isdigit():
        return ""
    return f"https://t.me/{raw.lstrip('@')}"

# ============================================================================
# Anime core — animedl/
# ============================================================================
MONGO_URL = os.getenv("MONGO_URL", "")
MONGO_NAME = os.getenv("MONGO_NAME", "animedl")

# Target chat the anime downloads are posted to (defaults to the requester).
TARGET_CHAT_ID = os.getenv("TARGET_CHAT_ID", "")
# Primary channel for posted episodes (optional).
MAIN_CHANNEL = os.getenv("MAIN_CHANNEL", "")
# Channel that receives operational logs (optional).
LOG_CHANNEL = os.getenv("LOG_CHANNEL", "")

# Ongoing-episode scheduler interval, in seconds.
SET_INTERVAL = _env_int("SET_INTERVAL", 60, minimum=30)

# Contact link shown by admin tooling (defaults to the bot owner's profile).
ADMIN_URL = os.getenv("ADMIN_URL", "")

# Force-subscription enforcement is opt-in. Disabled by default so an invalid
# or stale channel cannot block search, downloads, or callback handlers.
FSUB_ENABLED = _env_bool("FSUB_ENABLED", False)
# Force-subscription prompt image + link expiry (seconds).
FSUB_PIC = os.getenv("FSUB_PIC", "https://files.catbox.moe/bli70r.jpg")
FSUB_LINK_EXPIRY = _env_int("FSUB_LINK_EXPIRY", 600)
# Image used on the /start screen.
START_PIC = os.getenv("START_PIC", "https://files.catbox.moe/4b8jvw.jpg")

# ─── Filename & caption formats ───
FORMAT = os.getenv("FORMAT", "[S{season}-E{episode}] {title} [{quality}] [{audio}]")
CAPTION = os.getenv("CAPTION", "{FORMAT}")

# ─── Progress bar template ───
PROGRESS_BAR = os.getenv(
    "PROGRESS_BAR",
    """
<blockquote> {bar} </blockquote>
<blockquote>📁 <b>{title}</b>
⚡ Speed: {speed}
📦 {current} / {total}</blockquote>
""",
)

# ============================================================================
# Reliability: keep-alive & watchdog
# ============================================================================
# Self-ping loop that keeps PaaS dynos awake + optional external rendezvous URL
KEEP_ALIVE_ENABLED = _env_bool("KEEP_ALIVE_ENABLED", True)
KEEP_ALIVE_INTERVAL = _env_int("KEEP_ALIVE_INTERVAL", 600, minimum=30)      # seconds
KEEP_ALIVE_URL = os.getenv("KEEP_ALIVE_URL", "").strip() or None        # external URL to ping
# Fiona-style public liveness controls.  The old KEEP_ALIVE_URL setting remains
# a full-URL override; Render's automatic URL is converted to /live below.
KEEP_ALIVE_SELF_PING = _env_bool("KEEP_ALIVE_SELF_PING", True)
KEEP_ALIVE_SELF_PING_INTERVAL = _env_int(
    "KEEP_ALIVE_SELF_PING_INTERVAL", KEEP_ALIVE_INTERVAL, minimum=30)
KEEP_ALIVE_PING_TIMEOUT = _env_int("KEEP_ALIVE_PING_TIMEOUT", 10, minimum=1, maximum=60)
KEEP_ALIVE_SELF_PING_START_DELAY = min(300, _env_float(
    "KEEP_ALIVE_SELF_PING_START_DELAY", 25, minimum=0))
KEEP_ALIVE_PING_URL = os.getenv("KEEP_ALIVE_PING_URL", "").strip() or None
KEEP_ALIVE_HOST = os.getenv("KEEP_ALIVE_HOST", "0.0.0.0").strip() or "0.0.0.0"

# Watchdog (stall / memory / disk / connection / scheduled restart)
WATCHDOG_ENABLED = _env_bool("WATCHDOG_ENABLED", True)
WATCHDOG_INTERVAL = _env_int("WATCHDOG_INTERVAL", 60, minimum=10)            # seconds between checks
WATCHDOG_STALL_MIN = _env_int("WATCHDOG_STALL_MIN", 20, minimum=1)          # min without progress → cancel
WATCHDOG_MEM_SOFT_MB = _env_int("WATCHDOG_MEM_SOFT_MB", 1536, minimum=128)    # gc + cleanup
WATCHDOG_MEM_HARD_MB = _env_int("WATCHDOG_MEM_HARD_MB", 2560, minimum=256)    # restart (if auto)
WATCHDOG_MIN_FREE_MB = _env_int("WATCHDOG_MIN_FREE_MB", 1024, minimum=0)    # disk floor; below → refuse tasks
WATCHDOG_AUTO_RESTART = _env_bool("WATCHDOG_AUTO_RESTART", True)

# ─── Multi-source engine ───
# GogoAnime domain rotates often — override when it moves
GOGO_BASE = os.getenv("GOGO_BASE", "https://gogoanime.bid/")
# Optional self-hosted REST APIs (appear in the /manage source cycle when set)
ANIMEDL_CONSUMET_URL = os.getenv("ANIMEDL_CONSUMET_URL", "")
ANIMEDL_ANIWATCH_URL = os.getenv("ANIMEDL_ANIWATCH_URL", "")

# ─── Rotating reply images (comma-separated URLs; empty = plain text) ───
RESPONSE_IMAGES = [
    u.strip() for u in os.getenv(
        "RESPONSE_IMAGES",
        "https://files.catbox.moe/5oonsm.jpg,"
        "https://files.catbox.moe/9ufgme.jpg,"
        "https://files.catbox.moe/4b8jvw.jpg,"
        "https://files.catbox.moe/bli70r.jpg,"
        "https://files.catbox.moe/uce0lw.jpg,"
        "https://files.catbox.moe/is7q4q.jpg",
    ).split(",") if u.strip()
]

# ============================================================================
# Leech core — leechbot/
# ============================================================================
# Base directory for all leech scratch data.
_default_base = "/tmp/animedl"
if os.path.exists("/content"):  # Google Colab
    _default_base = "/content/animedl/BOT_WORK"

BASE_DIR = Path(os.getenv("LEECHBOT_BASE_DIR", _default_base))
WORK_PATH = BASE_DIR / "work"
DOWNLOADS_PATH = WORK_PATH / "downloads"
TEMP_PATH = BASE_DIR / "temp"
THUMBNAIL_PATH = BASE_DIR / "thumbnails"
SESSIONS_PATH = Path(os.getenv("SESSIONS_PATH", str(BASE_DIR / "sessions")))
LOGS_PATH = BASE_DIR / "logs"

for _p in [WORK_PATH, DOWNLOADS_PATH, TEMP_PATH, THUMBNAIL_PATH, SESSIONS_PATH, LOGS_PATH]:
    try:
        _p.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

HEARTBEAT_PATH = BASE_DIR / "heartbeat.json"

# ─── Telegram limits & transfer behaviour ───
MAX_FILE_SIZE = 2097152000          # 2 GB Telegram bot-API upload limit
MAX_VIDEO_SPLIT_SIZE = 1992294400   # 1.9 GB safe splitting threshold
AUTO_RETRY_COUNT = _env_int("AUTO_RETRY_COUNT", 3, minimum=0, maximum=10)
DEFAULT_UPLOAD_MODE = os.getenv("DEFAULT_UPLOAD_MODE", "media")  # media | document
BANDWIDTH_LIMIT = os.getenv("BANDWIDTH_LIMIT", "")  # e.g. "10M"

# ─── Telegram client tuning (WZGram) ───
# Bound the initial MTProto handshake. Wzgram's Connect.connect() otherwise
# calls Session.start() without a limit, so a dead endpoint can retry forever.
# The process supervisor still handles a later failure with backoff.
TELEGRAM_START_ATTEMPTS = _env_int("TELEGRAM_START_ATTEMPTS", 5, minimum=1, maximum=20)
# Worker tasks used by the shared client. WZGram's dispatcher is cheaper per
# update than upstream Pyrogram, so a high count is fine on small dynos; lower
# it if you see memory pressure in the console's watchdog card.
CLIENT_WORKERS = _env_int("CLIENT_WORKERS", 100, minimum=1, maximum=500)
# Parallel file transmissions per client (Telegram allows ~10-12).
MAX_CONCURRENT_TRANSMISSIONS = _env_int("MAX_CONCURRENT_TRANSMISSIONS", 10, minimum=1, maximum=64)
# Auto-sleep through FloodWaits up to this many seconds instead of dropping the
# update. 0 disables the guard.
FLOOD_SLEEP_THRESHOLD = _env_int("FLOOD_SLEEP_THRESHOLD", 60, minimum=0)

# ─── Health/dashboard web server ───
# Optional port for directly running leechbot.web.server locally.  The normal
# entry point serves the console and all API aliases on PORT/KEEP_ALIVE_PORT.
WEB_PORT = _env_int("WEB_PORT", 8081, minimum=1, maximum=65535)
WEB_TOKEN = os.getenv("WEB_TOKEN", "")

# ─── Google Drive mirror (optional) ───
TOKEN_PICKLE_PATH = os.getenv("TOKEN_PICKLE_PATH", str(BASE_DIR / "token.pickle"))

# ─── yt-dlp cookies (optional) ───
YTDL_COOKIES_FILE = os.getenv("YTDL_COOKIES_FILE", "")

# ─── Multi-user support for leech commands ───
# Comma-separated numeric user IDs. Empty = only the owner may leech.
ALLOWED_USERS = [
    int(x.strip()) for x in os.getenv("ALLOWED_USERS", "").split(",") if x.strip()
]


# ============================================================================
# Startup validation
# ============================================================================
REQUIRED = ("API_ID", "API_HASH", "BOT_TOKEN", "OWNER_ID", "MONGO_URL")


def missing_required() -> list:
    """Return the names of required settings that are not configured."""
    missing = []
    if not API_ID:
        missing.append("API_ID")
    if not API_HASH:
        missing.append("API_HASH")
    if not BOT_TOKEN:
        missing.append("BOT_TOKEN")
    if not OWNER_ID:
        missing.append("OWNER_ID")
    if not MONGO_URL:
        missing.append("MONGO_URL")
    return missing

# ============================================================================
# Anime catalog, Richgram and download engines
# ============================================================================
ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "anime_data")))
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", str(DATA_DIR / "downloads")))
SEARCH_LANES = _env_int("SEARCH_LANES", 12, minimum=1, maximum=64)
ARIA2_THREADS = _env_int("ARIA2_THREADS", 8, minimum=1, maximum=32)
# Global switch for the optional 18+ catalog. Regular users must also have
# Premium and opt in through /usettings; owner/admins can test after enabling it.
ALLOW_ADULT = _env_bool("ALLOW_ADULT", False)
# Premium custom emoji are always on (kept as a constant for old imports).
PREMIUM_EMOJI = True
# Optional JSON object mapping Unicode emoji to numeric Telegram custom emoji
# IDs belonging to this bot. Relative paths are resolved from the project root.
# If unset, assets/emoji.custom.json is used when present; otherwise the bundled
# assets/emoji.json stock IDs are used. Rejected IDs fall back to Unicode.
PREMIUM_EMOJI_FILE = _env_str("PREMIUM_EMOJI_FILE", "")
RICH_UI = _env_bool("RICH_UI", True)
