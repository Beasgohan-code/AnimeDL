# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================

"""
Task scheduler and orchestrator for download/upload workflows.
"""

import pytz
import shutil
import random
import logging
from time import time
from datetime import datetime
from wzgram import types

import config
import asyncio
from asyncio import sleep
from os import makedirs, path as ospath
from leechbot import OWNER, app, DUMP_ID
from leechbot.downloader.manager import calDownSize, get_d_name, downloadManager
from leechbot.utility.helper import getSize, applyCustomName, keyboard, sysINFO, is_google_drive, is_ytdl_link, is_mega, is_terabox, is_torrent
from leechbot.utility.handler import Leech, Unzip_Handler, Zip_Handler, SendLogs, cancelTask
from leechbot.utility.variables import BotStats

logger = logging.getLogger(__name__)


# =============================================================================
# Task Starter
# =============================================================================
async def task_starter(message, text: str):
    """
    Initiate a new task.

    Args:
        message: Telegram message object
        text: instruction text to send

    Returns:
        message: request message object
    """
    from leechbot.utility.variables import BOT

    await message.delete()

    if BOT.State.task_going:
        # Busy: report and leave `started` alone. Setting it here used to arm
        # the "waiting for your links" state for a user who was never given the
        # prompt, which wedged the next request.
        msg = await message.reply_text("<b>⏳ I'm Already Working! Please Wait...</b>")
        await sleep(15)
        await msg.delete()
        return None

    BOT.State.request_user_id = getattr(getattr(message, "from_user", None), "id", None) or OWNER
    _chat_id = getattr(getattr(message, "chat", None), "id", None)
    _from_id = getattr(getattr(message, "from_user", None), "id", None)
    BOT.State.request_dm = _chat_id if (_chat_id and _chat_id == _from_id) else None
    BOT.State.started = True
    return await message.reply_text(text)


# =============================================================================
# Main Task Scheduler
# =============================================================================
async def taskScheduler():
    """
    Main task scheduler that orchestrates the entire download/upload workflow.

    Guarantees the bot is released afterwards. SendLogs() is the only place
    that clears BOT.State.started/task_going and the console progress, and it
    is a plain sequential call at the end of Do_Leech/Do_Mirror — so ANY
    exception skipped it and left the bot permanently rejecting new requests
    with "I'm Already Working", including after a restart of the process that
    kept the stale status message.
    """
    from leechbot.utility.variables import BOT as _BOT
    from leechbot.utility.preferences import load_global_preferences

    # The owner-oriented leech panel has its own global document.  Load it at
    # execution time so a restart-safe panel choice reaches the pipeline without
    # borrowing a personal /usettings document from another Telegram user.
    await load_global_preferences()

    if _BOT.State.started_at is None:
        _BOT.State.started_at = asyncio.get_running_loop().time()

    try:
        await _taskScheduler_body()
    except asyncio.CancelledError:
        # /cancel: cancelTask() already reported to the user and reset state.
        logger.info("Task cancelled by user")
        _schedule_next_queued()
        raise
    except Exception as exc:  # noqa: BLE001 — this must never strand the bot
        await _release_after_failure(exc)
        # A dead task must not strand the queue either: drain once the bot has
        # been released. Each drain pops an item, so a run of failures still
        # terminates instead of looping.
        await _start_next_queued()
    else:
        await _start_next_queued()
    finally:
        # The item is no longer in flight, whichever way it ended. `next()`
        # sets Queue.current and nothing used to clear it, so the UIs reported
        # a running task for a queue that had already drained.
        _mark_queue_item_done()


def _mark_queue_item_done() -> None:
    from leechbot.utility.variables import Queue

    try:
        finish = getattr(Queue, "finish_current", None)
        if callable(finish):
            finish()
        elif not Queue.pending:
            Queue.clear()
    except Exception as exc:  # noqa: BLE001
        logger.debug("could not clear the queue's current item: %s", exc)


def _schedule_next_queued() -> None:
    """Fire-and-forget the queue drain (used on the cancellation path, where
    awaiting would immediately re-raise CancelledError)."""
    try:
        asyncio.get_running_loop().create_task(_start_next_queued())
    except Exception as exc:
        logger.debug("could not schedule queued task: %s", exc)


async def _start_next_queued() -> None:
    """Start the next queued request now that the bot is free.

    DownloadQueue had readers (/queue, /status, the console) but no writer and
    no drain, so a queued link could never run: the queue was decoration and
    the links were silently dropped. The busy path in handlers.py now enqueues,
    and this is the matching drain.
    """
    from leechbot.utility.variables import BOT, MSG, Queue

    if BOT.State.shutting_down:
        logger.debug("not draining queue: bot is shutting down")
        return

    item = Queue.next()
    if not item:
        return

    links = item.get("links") or []
    if not links:
        logger.warning("dropped an empty queue item")
        return

    BOT.SOURCE = list(links)
    BOT.Mode.mode = item.get("mode") or "leech"
    BOT.Mode.type = item.get("type") or "normal"
    BOT.Mode.gallery = False
    BOT.State.request_user_id = item.get("user_id") or OWNER
    BOT.State.request_dm = item.get("dm_chat_id")

    summary = f"<b>📋 Queued task starting</b>\n\n<blockquote>{len(links)} link(s) • "
    summary += f"{BOT.Mode.mode.capitalize()} as {BOT.Mode.type}</blockquote>"

    try:
        MSG.status_msg = await app.send_message(chat_id=OWNER, text=summary)
    except Exception as exc:  # noqa: BLE001 — client may be stopping
        logger.warning("could not announce queued task: %s", exc)
        # Put it back at the head so it is not lost, and drop the `current`
        # marker that next() just set — otherwise it is both "running" and
        # "pending" and the UI reports a task that never started.
        Queue.requeue(item)
        finish = getattr(Queue, "finish_current", None)
        if callable(finish):
            finish()
        return

    # Both flags, not just `started`: task_going is what /cancel and the
    # status/console "running" indicators key off. Leaving it False would make
    # a running queued task look idle and impossible to cancel.
    BOT.State.started = True
    BOT.State.task_going = True
    BOT.State.started_at = asyncio.get_running_loop().time()
    logger.info("starting queued task (%d links)", len(links))
    try:
        import console_api
        console_api.add_activity(f"📋 Queued task started — {len(links)} link(s)", "ok")
    except Exception:
        pass

    asyncio.get_running_loop().create_task(taskScheduler())


async def _release_after_failure(exc) -> None:
    """Reset every "busy" flag and tell the user the task died.

    This is the safety net for crashes that bypass SendLogs(). Without it the
    bot stayed in started=True AND task_going=True forever, answering every new
    request with "I'm Already Working".
    """
    from leechbot.utility.variables import BOT, MSG, Messages

    BOT.State.started = False
    BOT.State.task_going = False
    BOT.State.started_at = None
    logger.error("Task failed and was released: %s: %s", type(exc).__name__, exc)

    try:
        import console_api
        console_api.clear_progress()
        console_api.add_activity(f"❌ Task failed — {type(exc).__name__}: {exc}", "bad")
    except Exception:
        pass

    try:
        from uikit import error_panel
        await MSG.status_msg.edit_text(
            error_panel(
                "The task stopped before finishing", exc,
                hint="The bot is free again — send the link once more, or check "
                     "/health if it keeps failing.",
            )
        )
    except Exception as edit_exc:
        logger.debug("could not report task failure: %s", edit_exc)


async def _taskScheduler_body():
    from leechbot.utility.variables import BOT, MSG, BotTimes, Messages, Paths, Transfer, TaskError

    # Bail if bot is shutting down — see __main__.py:startup() and
    # callbacks.py:_handle_upload_type for the full shutdown flow.
    # This is a defensive check: _handle_upload_type should already have
    # prevented this call, but in case it was bypassed (e.g. via
    # task_starter for queued messages), we bail here too.
    if BOT.State.shutting_down:
        logger.warning("taskScheduler bailing: bot is shutting down")
        return

    # Determine task type
    is_dualzip = BOT.Mode.type == "undzip"
    is_unzip = BOT.Mode.type == "unzip"
    is_zip = BOT.Mode.type == "zip"
    is_dir = BOT.Mode.mode == "dir-leech"
    is_gallery = BOT.Mode.gallery

    # Reset messages
    Messages.download_name = ""
    Messages.task_msg = "<b>🎯 Task Mode:</b> "
    mode_label = "Gallery" if is_gallery else BOT.Mode.mode.capitalize()
    Messages.dump_task = Messages.task_msg + f"<code>{BOT.Mode.type.capitalize()} {mode_label} as {BOT.Setting.stream_upload}</code>\n\n<b>🔗 Sources:</b>"

    # Reset transfer state
    Paths.down_path = str(config.DOWNLOADS_PATH)
    Transfer.sent_file = []
    Transfer.sent_file_names = []
    Transfer.failed_uploads = []
    Transfer.down_bytes = [0, 0]
    Transfer.up_bytes = [0, 0]
    Transfer.total_down_size = 0
    Messages.download_name = ""
    Messages.task_msg = ""
    Messages.status_head = "<b>📥 Downloading</b>\n"

    # Handle directory leech
    if is_dir:
        if not ospath.exists(BOT.SOURCE[0]):
            TaskError.state = True
            TaskError.text = "Directory path does not exist"
            logger.error(TaskError.text)
            return

        if not ospath.exists(Paths.temp_dirleech_path):
            makedirs(Paths.temp_dirleech_path)

        Messages.dump_task += f"\n\n📁 `{BOT.SOURCE[0]}`"
        Transfer.total_down_size = getSize(BOT.SOURCE[0])
        Messages.download_name = ospath.basename(BOT.SOURCE[0])

    else:  # URL list
        for link in BOT.SOURCE:
            if is_google_drive(link):
                icon = "♻️"
            elif is_torrent(link):
                icon = "🧲"
                Messages.caution_msg = "\n\n⚠️ <b>Torrents Are Restricted In Some Environments</b>"
            elif is_ytdl_link(link):
                icon = "🏮"
            elif is_terabox(link):
                icon = "🍑"
            elif is_mega(link):
                icon = "💾"
            else:
                icon = "🔗"

            code_link = f"\n\n{icon} `{link}`"

            if len(Messages.dump_task + code_link) >= 4096:
                await MSG.sent_msg.reply_text(Messages.dump_task)
                Messages.dump_task = code_link
            else:
                Messages.dump_task += code_link

    # Add timestamp
    cdt = datetime.now(pytz.timezone("Asia/Kolkata"))
    dt = cdt.strftime(" %d-%m-%Y")
    Messages.dump_task += f"\n\n<b>📅 Date:</b> <code>{dt}</code>"

    # Create working directories
    if ospath.exists(Paths.WORK_PATH):
        shutil.rmtree(Paths.WORK_PATH, ignore_errors=True)
        makedirs(Paths.down_path)
    else:
        makedirs(Paths.WORK_PATH)
        makedirs(Paths.down_path)

    Messages.link_p = str(DUMP_ID)[4:]

    # Pick random hero image from assets/images/
    try:
        import glob as _glob
        images = _glob.glob(ospath.join(Paths.ASSETS_IMAGES, "*.jpg")) + \
                 _glob.glob(ospath.join(Paths.ASSETS_IMAGES, "*.png")) + \
                 _glob.glob(ospath.join(Paths.ASSETS_IMAGES, "*.webp"))
        if images:
            Paths.HERO_IMAGE = random.choice(images)
            Paths.DEFAULT_HERO = images[0]
        else:
            logger.warning("No hero images found in %s", Paths.ASSETS_IMAGES)
    except Exception:
        pass

    # Send task log
    MSG.sent_msg = await app.send_message(chat_id=DUMP_ID, text=Messages.dump_task, link_preview_options=types.LinkPreviewOptions(is_disabled=True))
    Messages.src_link = f"https://t.me/c/{Messages.link_p}/{MSG.sent_msg.id}"
    Messages.task_msg += f"[{BOT.Mode.type.capitalize()} {mode_label} as {BOT.Setting.stream_upload}]({Messages.src_link})\n\n"

    # Update status message
    await MSG.status_msg.delete()
    img = Paths.THMB_PATH if ospath.exists(Paths.THMB_PATH) else Paths.HERO_IMAGE
    logger.info("Status image: %s (exists: %s)", img, ospath.exists(img) if img else False)
    caption = Messages.task_msg + Messages.status_head + "\n📝 Initializing..." + sysINFO()

    if img and ospath.exists(img):
        try:
            MSG.status_msg = await app.send_photo(
                chat_id=OWNER,
                photo=img,
                caption=caption,
                reply_markup=keyboard()
            )
        except Exception as e:
            logger.error("send_photo failed: %s — falling back to text", e)
            MSG.status_msg = await app.send_message(
                chat_id=OWNER,
                text=caption,
                reply_markup=keyboard(),
                link_preview_options=types.LinkPreviewOptions(is_disabled=True)
            )
    else:
        MSG.status_msg = await app.send_message(
            chat_id=OWNER,
            text=caption,
            reply_markup=keyboard(),
            link_preview_options=types.LinkPreviewOptions(is_disabled=True)
        )

    # Calculate download size
    await calDownSize(BOT.SOURCE)

    # Get download name
    if not is_dir:
        await get_d_name(BOT.SOURCE[0])
    else:
        Messages.download_name = ospath.basename(BOT.SOURCE[0])

    # Prepare zip path if needed
    if is_zip:
        Paths.down_path = ospath.join(Paths.down_path, Messages.download_name)
        if not ospath.exists(Paths.down_path):
            makedirs(Paths.down_path)

    BotTimes.current_time = time()

    # Execute task
    if BOT.Mode.mode != "mirror":
        await Do_Leech(BOT.SOURCE, is_dir, BOT.Mode.ytdl, is_zip, is_unzip, is_dualzip)
    else:
        await Do_Mirror(BOT.SOURCE, BOT.Mode.ytdl, is_zip, is_unzip, is_dualzip)


# =============================================================================
# Leech Execution
# =============================================================================
async def Do_Leech(source, is_dir: bool, is_ytdl: bool, is_zip: bool, is_unzip: bool, is_dualzip: bool):
    """
    Execute leech task.

    Args:
        source: list of sources
        is_dir: directory leech flag
        is_ytdl: YT-DLP mode flag
        is_zip: zip output flag
        is_unzip: unzip input flag
        is_dualzip: unzip then zip flag
    """
    from leechbot.utility.variables import Paths, Messages, Transfer, BOT
    if is_dir:
        for s in source:
            if not ospath.exists(s):
                logger.error("Directory does not exist")
                await cancelTask("Directory does not exist")
                return

            Paths.down_path = s

            if is_zip:
                await Zip_Handler(Paths.down_path, True, False)
                await Leech(Paths.temp_zpath, True)
            elif is_unzip:
                await Unzip_Handler(Paths.down_path, False)
                await Leech(Paths.temp_unzip_path, True)
            elif is_dualzip:
                await Unzip_Handler(Paths.down_path, False)
                await Zip_Handler(Paths.temp_unzip_path, True, True)
                await Leech(Paths.temp_zpath, True)
            else:
                if ospath.isdir(s):
                    await Leech(Paths.down_path, False)
                else:
                    Transfer.total_down_size = ospath.getsize(s)
                    makedirs(Paths.temp_dirleech_path)
                    shutil.copy(s, Paths.temp_dirleech_path)
                    Messages.download_name = ospath.basename(s)
                    await Leech(Paths.temp_dirleech_path, True)
    else:
        await downloadManager(source, is_ytdl)
        Transfer.total_down_size = getSize(Paths.down_path)
        applyCustomName()

        if is_zip:
            await Zip_Handler(Paths.down_path, True, True)
            await Leech(Paths.temp_zpath, True)
        elif is_unzip:
            await Unzip_Handler(Paths.down_path, True)
            await Leech(Paths.temp_unzip_path, True)
        elif is_dualzip:
            await Unzip_Handler(Paths.down_path, True)
            await Zip_Handler(Paths.temp_unzip_path, True, True)
            await Leech(Paths.temp_zpath, True)
        else:
            await Leech(Paths.down_path, True)

    await SendLogs(True)
    BotStats.total_downloaded += sum(Transfer.down_bytes)
    BotStats.total_uploaded += sum(Transfer.up_bytes)


# =============================================================================
# Mirror Execution
# =============================================================================
async def Do_Mirror(source, is_ytdl: bool, is_zip: bool, is_unzip: bool, is_dualzip: bool):
    """
    Execute mirror task (upload to Google Drive).

    Args:
        source: list of sources
        is_ytdl: YT-DLP mode flag
        is_zip: zip output flag
        is_unzip: unzip input flag
        is_dualzip: unzip then zip flag
    """
    from leechbot.utility.variables import Paths, Messages, Transfer
    if not ospath.exists(Paths.MOUNTED_DRIVE):
        await cancelTask("Google Drive is not mounted")
        return

    if not ospath.exists(Paths.mirror_dir):
        makedirs(Paths.mirror_dir)

    await downloadManager(source, is_ytdl)
    Transfer.total_down_size = getSize(Paths.down_path)
    applyCustomName()

    if is_zip:
        await Zip_Handler(Paths.down_path, True, True)
        shutil.copytree(Paths.temp_zpath, Paths.mirror_dir, dirs_exist_ok=True)
    elif is_unzip:
        await Unzip_Handler(Paths.down_path, True)
        shutil.copytree(Paths.temp_unzip_path, Paths.mirror_dir, dirs_exist_ok=True)
    elif is_dualzip:
        await Unzip_Handler(Paths.down_path, True)
        await Zip_Handler(Paths.temp_unzip_path, True, True)
        shutil.copytree(Paths.temp_zpath, Paths.mirror_dir, dirs_exist_ok=True)
    else:
        shutil.copytree(Paths.down_path, Paths.mirror_dir, dirs_exist_ok=True)

    await SendLogs(False)
    BotStats.total_downloaded += sum(Transfer.down_bytes)
