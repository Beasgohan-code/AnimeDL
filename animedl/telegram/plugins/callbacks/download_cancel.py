"""❌ Cancel button on the live Downloading card."""
import logging

from wzgram import Client, filters

import config
from animedl.core.database import db
from animedl.telegram.download import request_cancel

logger = logging.getLogger(__name__)


@Client.on_callback_query(filters.regex(r"^dl_cancel_[0-9a-f]{8}$"))
async def cancel_download_callback(client: Client, callback_query):
    """Cancel a running transfer.

    Only the person who started the download, the owner, or an admin may
    cancel it; everyone else is refused without touching the transfer.
    """
    user_id = callback_query.from_user.id
    token = callback_query.data.rsplit("_", 1)[-1]
    try:
        privileged = user_id == config.OWNER_ID or await db.is_admin(user_id)
    except Exception as exc:  # noqa: BLE001 - a DB outage must not block cancel
        logger.debug("Admin lookup failed during cancel: %s", exc)
        privileged = False
    result = request_cancel(token, None if privileged else user_id)
    if result == "ok":
        text = "❌ Cancelling…"
    elif result == "forbidden":
        text = "Only the person who started this download can cancel it."
    else:
        text = "This download has already finished."
    try:
        await callback_query.answer(text, show_alert=result == "forbidden")
    except Exception as exc:  # noqa: BLE001
        logger.debug("Cancel answer failed: %s", exc)
