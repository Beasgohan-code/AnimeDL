# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================
# License   : MIT License
# =============================================================================

"""
Auto-rename template command.

Set a template for automatic file renaming using placeholders.
"""

import logging

from wzgram import filters

from leechbot import app
from leechbot.utility.variables import BOT
from leechbot.utility.helper import message_deleter
import uikit

logger = logging.getLogger(__name__)


@app.on_message(filters.command("autorename") & filters.private)
async def autorename_command(client, message):
    """Set auto-rename template for files."""
    if len(message.command) < 2:
        current_template = BOT.Setting.autorename_template
        current = (uikit.kv([("Current", uikit.code(current_template))]) if current_template
                   else uikit.note("No template is set yet."))
        msg = await uikit.reply(message, uikit.panel(
            "🏷️ Auto-Rename Template",
            current,
            uikit.kv([("Usage", uikit.code("/autorename <template>"))]),
            uikit.heading("Examples", level=4),
            uikit.kv([
                ("Anime", uikit.code("[S{season} E{episode}] Anime Title")),
                ("Video", uikit.code("[S{season} E{episode}] One Piece [{quality}] [{audio}]")),
            ]),
            uikit.note("Leave off the extension (.mkv or .mp4). The bot applies the template "
                       "to new files."),
            uikit.note("To clear it: <code>/autorename clear</code>"),
            level=3), client=client)
    elif message.command[1].lower() == "clear":
        BOT.Setting.autorename_template = ""
        msg = await uikit.reply(message, uikit.panel(
            "✅ Template Cleared", uikit.note("New files keep their original names."), level=3),
            client=client)
    else:
        BOT.Setting.autorename_template = " ".join(message.command[1:])
        msg = await uikit.reply(message, uikit.panel(
            "🏷️ Template Saved",
            uikit.kv([("Template", uikit.code(BOT.Setting.autorename_template))]),
            uikit.note("The bot will use this pattern to rename new files."),
            level=3), client=client)
    await message_deleter(message, msg)
