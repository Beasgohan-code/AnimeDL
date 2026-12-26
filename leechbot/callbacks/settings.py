# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
All inline keyboard callback query handlers.

Each callback category is handled by a dedicated async function
for clarity, testability, and maintainability.
"""

import os
import logging
import html

from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup
from leechbot.utility.variables import BOT, Paths
from leechbot.utility.helper import send_settings
import config

logger = logging.getLogger(__name__)



from .common import safe_answer

# =============================================================================
# Video Settings
# =============================================================================
async def _handle_video_settings(client, callback_query):
    """Show video settings submenu."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    current_format = str(getattr(BOT.Options, "video_out", "mp4") or "mp4").lower()
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✂️ Split", callback_data="split-true"),
            InlineKeyboardButton("Zip 🗜️", callback_data="split-false"),
        ],
        [
            InlineKeyboardButton("🔄 Convert", callback_data="convert-true"),
            InlineKeyboardButton("Skip ⏭️", callback_data="convert-false"),
        ],
        [
            InlineKeyboardButton(f"{'✅ ' if current_format == 'mp4' else ''}MP4", callback_data="mp4"),
            InlineKeyboardButton(f"{'✅ ' if current_format == 'mkv' else ''}MKV", callback_data="mkv"),
        ],
        [InlineKeyboardButton("🏷️ Metadata", callback_data="metadata")],
        [
            InlineKeyboardButton("👍 High Quality", callback_data="q-High"),
            InlineKeyboardButton("Low Quality 👎", callback_data="q-Low"),
        ],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])

    await uikit.edit(callback_query.message, uikit.panel(
        "⚙️ Video Settings",
        uikit.kv([
            ("Convert", uikit.code(BOT.Setting.convert_video)),
            ("Split", uikit.code(BOT.Setting.split_video)),
            ("Output", uikit.code(current_format.upper())),
            ("Quality", uikit.code(BOT.Setting.convert_quality)),
        ]),
        uikit.note("Output format applies when Convert is enabled. Metadata can also be added to MP4/MKV files without re-encoding."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

# =============================================================================
# Caption Settings
# =============================================================================
async def _handle_caption_settings(client, callback_query):
    """Show caption style submenu."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("Monospace", callback_data="code-Monospace"),
            InlineKeyboardButton("Bold", callback_data="b-Bold"),
        ],
        [
            InlineKeyboardButton("Italic", callback_data="i-Italic"),
            InlineKeyboardButton("Underline", callback_data="u-Underlined"),
        ],
        [InlineKeyboardButton("Regular", callback_data="p-Regular")],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])

    await uikit.edit(callback_query.message, uikit.panel(
        "📝 Caption Font Style",
        uikit.kv([("Current", uikit.code(BOT.Setting.caption))]),
        uikit.note("Pick a style below. It applies to the caption of every upload."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

# =============================================================================
# Thumbnail Settings
# =============================================================================
async def _handle_thumb_settings(client, callback_query):
    """Show file-picture mode and custom-image controls."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup
    from media_utils import normalize_picture_mode

    current = normalize_picture_mode(getattr(BOT.Setting, "file_picture_mode", "Auto"))
    custom_set = bool(BOT.Setting.thumbnail)
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'✅ ' if current == 'Auto' else ''}Auto", callback_data="picture-auto"),
            InlineKeyboardButton(f"{'✅ ' if current == 'Custom' else ''}Custom", callback_data="picture-custom"),
            InlineKeyboardButton(f"{'✅ ' if current == 'Off' else ''}Off", callback_data="picture-off"),
        ],
        [InlineKeyboardButton("🗑️ Delete Custom Image", callback_data="del-thumb")],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])

    await uikit.edit(callback_query.message, uikit.panel(
        "🖼️ File Pictures",
        uikit.kv([
            ("Mode", uikit.code(current)),
            ("Custom image", "✅ Set" if custom_set else "🚫 None"),
        ]),
        uikit.note("Auto prefers your image, then uses a video frame. Custom uses only your image. Off sends no picture."),
        uikit.note("💡 Send a private photo to save a custom image."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)


async def _handle_metadata_settings(client, callback_query):
    """Show metadata and caption-template controls."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    enabled = bool(BOT.Setting.metadata_enabled)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"{'✅ ' if enabled else ''}Metadata: {'On' if enabled else 'Off'}",
            callback_data="metadata-toggle",
        )],
        [InlineKeyboardButton("🏷️ Title template", callback_data="metadata-title")],
        [InlineKeyboardButton("✍️ Author", callback_data="metadata-author")],
        [InlineKeyboardButton("💬 Caption / comment", callback_data="metadata-caption")],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])
    import uikit
    card = uikit.panel(
        "🏷️ Metadata Settings",
        uikit.kv([
            ("Status", uikit.code("On" if enabled else "Off")),
            ("Title", uikit.code(BOT.Setting.metadata_title or "automatic filename")),
            ("Author", uikit.code(BOT.Setting.metadata_author or "none")),
            ("Caption / comment", uikit.code(BOT.Setting.metadata_caption or "none")),
        ]),
        uikit.note("Templates support {title}, {filename}, {name}, {episode} and {author}."),
        uikit.note("Metadata is embedded by stream copy; the caption template also styles the upload caption.",
                   expandable=True),
        level=3,
    )
    await uikit.edit(callback_query.message, card, client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

async def _handle_delete_thumb(client, callback_query):
    """Delete the stored thumbnail."""
    if os.path.exists(Paths.THMB_PATH):
        try:
            os.remove(Paths.THMB_PATH)
        except OSError as e:
            logger.warning("Failed to delete thumbnail: %s", e)
    BOT.Setting.thumbnail = False
    BOT.Setting.media_options_enabled = True
    await send_settings(client, callback_query.message, callback_query.message.id, False)
    await safe_answer(callback_query, "Thumbnail deleted ✓")

# =============================================================================
# Auto-Delete Menu
# =============================================================================
async def _handle_autodelete_menu(client, callback_query):
    """Show auto-delete settings submenu."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                f"✅ Auto-Delete: {'ON' if BOT.Setting.auto_delete else 'OFF'}",
                callback_data="toggle_autodelete",
            )
        ],
        [InlineKeyboardButton("⏱️ Set Delay", callback_data="set_autodelete_delay")],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])
    await uikit.edit(callback_query.message, uikit.panel(
        "⏳ Auto-Delete Messages",
        uikit.kv([
            ("Status", uikit.code("Enabled" if BOT.Setting.auto_delete else "Disabled")),
            ("Delay", uikit.code(f"{BOT.Setting.auto_delete_delay} seconds")),
        ]),
        uikit.note("When enabled, bot messages will be auto-deleted after the delay."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

# =============================================================================
# Photo Mode Menu
# =============================================================================
async def _handle_photo_mode_menu(client, callback_query):
    """Show photo upload mode submenu."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    current = BOT.Setting.photo_mode
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"{'✅ ' if current == 'Group' else ''}📦 Group (batch of 10)",
            callback_data="photo-group",
        )],
        [InlineKeyboardButton(
            f"{'✅ ' if current == 'Single' else ''}📷 Single (one by one)",
            callback_data="photo-single",
        )],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])
    await uikit.edit(callback_query.message, uikit.panel(
        "📸 Photo Upload Mode",
        uikit.kv([("Current", uikit.code(current))]),
        uikit.note("📦 Group — send photos in batches of 10 (faster)."),
        uikit.note("📷 Single — send each photo individually."),
        uikit.note("💡 Group mode uses Telegram media groups (max 10)."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

# =============================================================================
# Screenshot Settings Menu
# =============================================================================
async def _handle_screenshot_menu(client, callback_query):
    """Show auto-screenshot settings submenu."""
    from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup

    status = "✅ ON" if BOT.Setting.auto_screenshot else "❌ OFF"
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                f"📸 Auto-SS: {'ON' if BOT.Setting.auto_screenshot else 'OFF'}",
                callback_data="toggle_autoss",
            )
        ],
        [
            InlineKeyboardButton("➖", callback_data="ss-count-minus"),
            InlineKeyboardButton(f"Count: {BOT.Setting.screenshot_count}", callback_data="noop"),
            InlineKeyboardButton("➕", callback_data="ss-count-plus"),
        ],
        [InlineKeyboardButton("💬 Watermark", callback_data="set_ss_watermark")],
        [InlineKeyboardButton("❰ Back", callback_data="back")],
    ])
    await uikit.edit(callback_query.message, uikit.panel(
        "📸 Auto-Screenshot Settings",
        uikit.kv([
            ("Status", uikit.code(status)),
            ("Count", uikit.code(BOT.Setting.screenshot_count)),
            ("Watermark", uikit.code(BOT.Setting.screenshot_watermark or "None")),
        ]),
        uikit.note("Screenshots are taken after video upload completes. Extracted from the local file (no re-download). Sent as a batch to the dump channel."),
        level=3,
    ), client=client, reply_markup=keyboard)
    await safe_answer(callback_query)

