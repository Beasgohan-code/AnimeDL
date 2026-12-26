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
import uikit
import sys
import logging
from datetime import datetime
from asyncio import get_running_loop

from wzgram.types import InlineKeyboardButton, InlineKeyboardMarkup
from leechbot import app, OWNER
from leechbot.utility.variables import BOT, MSG, BotTimes, Paths
from leechbot.utility.handler import cancelTask
from leechbot.utility.helper import send_settings, sysINFO, sysINFO_full, status_keyboard
import config

logger = logging.getLogger(__name__)



from .common import safe_answer

# =============================================================================
# Do Update
# =============================================================================
async def _handle_do_update(client, callback_query):
    """Handle the update action."""
    from leechbot.updater import perform_update

    await uikit.edit(callback_query.message, uikit.notice("🔄 Updating…", "Please wait while the bot pulls the latest code."))
    await safe_answer(callback_query, "Updating...")

    result = perform_update()

    if result["success"]:
        await uikit.edit(callback_query.message, uikit.panel("✅ Update Complete", uikit.kv([
            ("New commit", uikit.code(result['new_commit'])),
        ]) + uikit.note("⚠️ Restart required. Bot will restart automatically.")
          + uikit.note(uikit.esc(str(result['message'][:1000]))), level=3))
        logger.info("Restarting after update...")
        try:
            os.execv(sys.executable, [sys.executable, "-m", "leechbot"])
        except Exception as e:
            logger.error("Restart failed: %s", e)
            await uikit.edit(callback_query.message, uikit.panel("✅ Update Complete", uikit.kv([
                ("New commit", uikit.code(result['new_commit'])),
            ]) + uikit.note("⚠️ Auto-restart failed. Please restart manually.")
              + uikit.note("python3 -m leechbot"), level=3))
    else:
        await uikit.edit(callback_query.message, uikit.notice(
            "❌ Update Failed", str(result['message'][:500])))

