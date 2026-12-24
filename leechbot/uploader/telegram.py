# AnimeDL — leech module. Based on LeechBot (MIT License) — see LICENSES/LeechBot-LICENSE.
# =============================================================================

"""
Telegram uploader module.

Handles uploading files to Telegram with progress tracking.
Optimized for speed: larger chunk_size reduces round-trips.
"""

import os
import logging
import asyncio
import html
from typing import Optional
from PIL import Image
from asyncio import sleep
from os import path as ospath
from datetime import datetime
from wzgram import types
from wzgram.errors import FloodWait
from wzgram.types import InputMediaPhoto  # <--- Added for batch upload
from leechbot.utility.variables import BOT, Transfer, BotTimes, Messages, MSG, Paths
from leechbot.utility.helper import (
    sizeUnit, fileType, getTime, status_bar, thumbMaintainer,
    custom_thumbnail_path,
)
from media_utils import upload_caption

logger = logging.getLogger(__name__)


class UploadFailed(RuntimeError):
    """Raised when a file could not be uploaded to Telegram.

    upload_file() used to swallow every non-FloodWait exception and return
    None, so the caller recorded the full file size as uploaded and the final
    summary reported success for a file the user never received.
    """

    def __init__(self, real_name: str, reason, *, retriable: bool = False):
        self.real_name = real_name
        self.reason = reason
        self.retriable = retriable
        super().__init__(f"{real_name}: {reason}")


def _friendly_upload_reason(exc) -> str:
    """Turn Telegram's error into something a reader can act on."""
    text = str(exc)
    low = text.lower()
    if "too big" in low or "file_too_big" in low or "413" in low:
        return "the file exceeds Telegram's upload limit"
    if "file_parts" in low or "fileparts" in low:
        return "the file is too large for Telegram's API"
    if "chat_write_forbidden" in low or "not enough rights" in low:
        return "the bot cannot post in the target chat"
    if "chat_not_found" in low or "peer id" in low or "peer_id" in low:
        return "the target chat could not be found"
    if "timeout" in low or "connection" in low or "network" in low:
        return "the connection dropped during upload"
    if "entity_bounds" in low or "no such file" in low or "not found" in low:
        return "the downloaded file could not be read from disk"
    if "file_emoji" in low or "file_reference" in low:
        return "Telegram rejected the upload reference — retry the task"
    if "flood" in low:
        return "Telegram rate-limited the upload"
    if "unauthorized" in low or "auth_key" in low:
        return "the bot session is no longer authorised"
    if "api_id" in low or "api_hash" in low:
        return "the bot credentials were rejected"
    return text[:200]

# Upload chunk size — 5MB (default Pyrogram is 1MB).
# Larger chunks = fewer HTTP round-trips = faster upload.
# Telegram supports up to 50MB chunks for bots; 5MB is a good speed/memory balance.
UPLOAD_CHUNK_SIZE = 10 * 1024 * 1024  # 10MB


async def _notify_upload_failure(real_name: str, reason: str) -> None:
    """Edit the status card so the user sees WHY their file never arrived.

    Before this, a failed upload left the status bar frozen at some percentage
    with no explanation, and the task summary still claimed success.
    """
    try:
        text = (
            "<b>❌ Upload Failed</b>\n\n"
            f"📄 <code>{real_name}</code>\n"
            f"⚠️ <b>Reason:</b> <code>{reason}</code>\n\n"
            "<i>The file was downloaded successfully but could not be sent to "
            "Telegram. The bytes are still on disk — retry with /retry, or use "
            "document mode for oversized media.</i>"
        )
        await MSG.status_msg.edit_text(text)
    except Exception as exc:  # status card is best-effort
        logger.debug("could not report upload failure: %s", exc)


# =============================================================================
# Upload Progress Callback
# =============================================================================
async def progress_bar(current: int, total: int):
    """
    Update upload progress.

    Args:
        current: bytes uploaded for this file
        total: total file size (from Pyrogram)
    """
    elapsed = max((datetime.now() - BotTimes.task_start).total_seconds(), 0.01)

    if current > 0 and elapsed > 0:
        upload_speed = current / elapsed
    else:
        upload_speed = 4 * 1024 * 1024  # Default 4MB/s

    file_total = total if total > 0 else Transfer.total_down_size
    remaining = max(file_total - current, 0)
    eta = remaining / upload_speed if upload_speed > 0 else 0
    percentage = min(current / max(file_total, 1) * 100, 100)

    await status_bar(
        down_msg=Messages.status_head,
        speed=f"{sizeUnit(upload_speed)}/s",
        percentage=percentage,
        eta=getTime(eta),
        done=sizeUnit(current),
        left=sizeUnit(file_total),
        engine="Telegram 📤"
    )


def _caption_for_upload(real_name: str) -> str:
    """Build a safe styled caption, including the optional metadata template."""
    style = getattr(BOT.Options, "caption", "code") or "code"
    if style not in {"code", "b", "i", "u", "p"}:
        style = "code"
    template = ""
    if getattr(BOT.Setting, "metadata_enabled", False):
        template = getattr(BOT.Setting, "metadata_caption", "") or ""
    text = upload_caption(
        filename=real_name,
        prefix=getattr(BOT.Setting, "prefix", "") or "",
        suffix=getattr(BOT.Setting, "suffix", "") or "",
        template=template,
        author=getattr(BOT.Setting, "metadata_author", "") or "",
    )
    # User-provided filenames and metadata are text, not Telegram markup.
    return f"<{style}>{html.escape(text, quote=False)}</{style}>"


# =============================================================================
# Main Upload Function
# =============================================================================
async def _copy_to_requester_dm(sent_msg):
    """Copy an uploaded file into the requester's DM (any-link downloads).

    Files are uploaded into the task log channel (DUMP_ID); when the request
    came from a private chat, the same upload is copied back to that user.
    """
    try:
        target_dm = getattr(BOT.State, "request_dm", None)
        sent_chat = getattr(getattr(sent_msg, "chat", None), "id", None)
        if not target_dm or not sent_chat or target_dm == sent_chat:
            return
        from leechbot import app as _app
        await _app.copy_message(
            chat_id=target_dm,
            from_chat_id=sent_chat,
            message_id=sent_msg.id,
        )
    except Exception as exc:  # noqa: BLE001 - DM copy must never fail an upload
        logger.debug("DM copy failed: %s", exc)


async def upload_file(file_path: str, real_name: str, _retry_depth: int = 0):
    """
    Upload file to Telegram.

    Args:
        file_path: path to file
        real_name: original filename
    """
    BotTimes.task_start = datetime.now()

    # Last line of defence: never hand Telegram a zero-byte file. An engine that
    # exits 0 after a silently failed merge can leave an empty container, and
    # uploading it reports success for an episode the user cannot watch.
    try:
        if ospath.getsize(file_path) == 0:
            raise UploadFailed(real_name, "the file is empty (0 bytes) — the "
                               "download produced no data", retriable=True)
    except OSError as exc:
        raise UploadFailed(real_name, f"the file is unreadable: {exc}",
                           retriable=False) from exc

    # Build a styled caption without allowing filenames/metadata to break HTML.
    caption = _caption_for_upload(real_name)

    # Determine file type.  Document mode keeps the real container; conversion
    # is handled by the leech preparation pipeline, never by renaming bytes.
    type_ = fileType(file_path)
    f_type = type_ if BOT.Options.stream_upload else "document"

    try:
        if f_type == "video":
            # Video upload.  thumbMaintainer applies Auto/Custom/Off and still
            # returns duration when pictures are disabled.
            thmb_path, seconds = thumbMaintainer(file_path, original_name=real_name)

            # Use only a valid, readable image; a stale thumbnail must not make
            # an otherwise valid video upload fail.
            if thmb_path and ospath.isfile(thmb_path):
                try:
                    with Image.open(thmb_path) as img:
                        width, height = img.size
                except Exception:
                    thmb_path = None
                    width, height = 0, 0
            else:
                width, height = 0, 0
                thmb_path = None

            MSG.sent_msg = await MSG.sent_msg.reply_video(
                video=file_path,
                supports_streaming=True,
                width=width,
                height=height,
                caption=caption,
                thumb=thmb_path,
                duration=max(0, int(seconds or 0)),
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )

        elif f_type == "audio":
            # Audio uploads can use a saved picture, but never an automatic
            # video frame.  Custom and Off are honored here as well.
            thmb_path = custom_thumbnail_path()

            MSG.sent_msg = await MSG.sent_msg.reply_audio(
                audio=file_path,
                caption=caption,
                thumb=thmb_path,
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )

        elif f_type == "photo":
            # Photo upload (single, kept for backward compatibility)
            MSG.sent_msg = await MSG.sent_msg.reply_photo(
                photo=file_path,
                caption=caption,
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )

        else:
            # Document upload: video documents still get the selected video
            # picture; other documents use only an enabled custom picture.
            if type_ == "video":
                thmb_path, _ = thumbMaintainer(file_path, original_name=real_name)
            else:
                thmb_path = custom_thumbnail_path()

            MSG.sent_msg = await MSG.sent_msg.reply_document(
                document=file_path,
                caption=caption,
                thumb=thmb_path,
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )

        # Track sent files
        Transfer.sent_file.append(MSG.sent_msg)
        Transfer.sent_file_names.append(real_name)
        await _copy_to_requester_dm(MSG.sent_msg)
        try:
            import console_api
            console_api.add_activity(f"Uploaded to Telegram — {real_name}", "ok")
        except Exception:
            pass

        return MSG.sent_msg

    except asyncio.CancelledError:
        # Bot is shutting down (SIGINT/SIGTERM, Colab runtime disconnect,
        # or the /restart command). The current upload was cancelled mid-
        # stream by Pyrogram's dispatcher draining pending handlers.
        # Log a clean message instead of letting the CancelledError propagate
        # and produce a scary traceback at the top of the user's log.
        logger.warning(
            "Upload of %s cancelled (bot shutting down) — partial upload discarded",
            real_name,
        )
        raise  # Re-raise so the dispatcher knows to stop, but the warning is logged

    except FloodWait as e:
        if _retry_depth >= 10:
            logger.error("FloodWait exceeded max retries for %s", real_name)
            raise UploadFailed(real_name, "Telegram kept rate-limiting the upload",
                               retriable=True) from e
        logger.warning("Flood wait: waiting %s seconds (retry %s/10)",
                       e.value, _retry_depth + 1)
        await sleep(e.value + 1)  # +1s safety margin
        return await upload_file(file_path, real_name, _retry_depth=_retry_depth + 1)

    except Exception as e:
        # Never swallow this: the caller marks the byte count and the summary
        # reports success. Surface it, tell the user, and let the task fail
        # honestly so it can be retried.
        reason = _friendly_upload_reason(e)
        logger.error("Upload of %s failed: %s (%s)", real_name, reason, type(e).__name__)
        try:
            Transfer.failed_uploads.append(real_name)
        except Exception:
            pass
        try:
            import console_api
            console_api.add_activity(f"❌ Upload failed — {real_name}: {reason}", "bad")
        except Exception:
            pass
        try:
            await _notify_upload_failure(real_name, reason)
        except Exception:
            pass
        raise UploadFailed(real_name, reason) from e


# =============================================================================
# Batch Photo Upload (New) 29-04-2026
# =============================================================================
async def _upload_photo_with_progress(file_path: str, caption: Optional[str], photo_idx: int, total_photos: int, processed: int, _retry_depth: int = 0):
    """
    Upload a single photo with progress tracking and return its file_id.

    Since reply_media_group() doesn't support progress callbacks, we upload
    each photo individually first (with full progress bar), grab the file_id,
    then delete the temporary message. The file_id is later used in the
    media group call which is instant (no re-upload).

    Args:
        file_path: path to photo file
        caption: caption text (only for first photo in group, else None)
        photo_idx: 0-based index of this photo within the current batch
        total_photos: total number of photos across all batches
        processed: number of photos already uploaded in previous batches

    Returns:
        file_id string on success, None on failure
    """
    real_name = ospath.basename(file_path)
    current_global = processed + photo_idx + 1
    Messages.status_head = (
        f"<b>📸 Uploading Photos</b> <code>{current_global}/{total_photos}</code>\n\n"
        f"<code>{real_name}</code>\n"
    )

    BotTimes.task_start = datetime.now()

    # Convert .webp to .png if needed (Telegram doesn't accept .webp as photo)
    upload_path = file_path
    if file_path.lower().endswith('.webp'):
        try:
            png_path = file_path.rsplit('.', 1)[0] + '.png'
            with Image.open(file_path) as img:
                img.save(png_path, 'PNG')
            upload_path = png_path
        except Exception as e:
            logger.warning(f"Failed to convert webp to png: {e}, sending as document")
            upload_path = file_path

    try:
        # If conversion failed or file is still .webp, send as document
        if upload_path.lower().endswith('.webp'):
            temp_msg = await MSG.sent_msg.reply_document(
                document=upload_path,
                caption=caption,
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )
            file_id = temp_msg.document.file_id
        else:
            temp_msg = await MSG.sent_msg.reply_photo(
                photo=upload_path,
                caption=caption,
                progress=progress_bar,
                reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id),
            )
            file_id = temp_msg.photo.file_id

        # Delete the temporary individual photo message
        try:
            await temp_msg.delete()
        except Exception:
            pass

        # Clean up converted file if we created one
        if upload_path != file_path and ospath.exists(upload_path):
            try:
                ospath.remove(upload_path)
            except Exception:
                pass

        return file_id

    except FloodWait as e:
        if _retry_depth >= 10:
            logger.error("FloodWait max retries (10) reached for photo upload")
            return None
        logger.warning(f"Flood wait: waiting {e.value} seconds (retry {_retry_depth + 1}/10)")
        await sleep(e.value)
        return await _upload_photo_with_progress(file_path, caption, photo_idx, total_photos, processed, _retry_depth + 1)

    except Exception as e:
        logger.error(f"Photo upload error ({real_name}): {e}")
        return None


async def upload_photos_batch(photo_paths: list, remove: bool = False):
    """
    Upload multiple photos in batches of 10 using media groups.

    Each photo is uploaded individually first with a full progress bar
    (speed, ETA, percentage), then grouped into albums via file_id.
    The media group send is instant since files are already on Telegram servers.

    Args:
        photo_paths: list of absolute paths to photo files
        remove: whether to remove files after successful upload
    """
    if not photo_paths:
        return

    total_photos = len(photo_paths)
    batch_size = 10
    processed = 0
    failed_photos = []
    i = 0

    while i < total_photos:
        batch = photo_paths[i:i + batch_size]
        media_group = []
        batch_names = []

        # Update batch label
        batch_label = f"{processed + 1}–{min(processed + batch_size, total_photos)}"

        for idx, file_path in enumerate(batch):
            real_name = ospath.basename(file_path)
            batch_names.append(real_name)

            # Caption only on first photo of each group
            caption = None
            if idx == 0:
                caption = f"<{BOT.Options.caption}>{BOT.Setting.prefix} {real_name} {BOT.Setting.suffix}</{BOT.Options.caption}>"

            # Upload individually with progress → get file_id
            file_id = await _upload_photo_with_progress(
                file_path, caption, idx, total_photos, processed
            )

            if file_id:
                media_group.append(InputMediaPhoto(media=file_id))
            else:
                # Do NOT count bytes for a photo that never reached Telegram —
                # the transfer totals are what the user is told they got.
                logger.warning("Skipping %s — upload failed, not counted", real_name)
                failed_photos.append(real_name)
                try:
                    Transfer.failed_uploads.append(real_name)
                except Exception:
                    pass
                continue

            try:
                Transfer.up_bytes.append(os.stat(file_path).st_size)
            except OSError:
                pass

        try:
            if media_group:
                # Send the media group (instant — files already on servers)
                Messages.status_head = (
                    f"<b>📤 Grouping Photos</b> <code>{batch_label}/{total_photos}</code>\n\n"
                )
                await status_bar(
                    down_msg=Messages.status_head,
                    speed="—",
                    percentage=min((processed / max(total_photos, 1)) * 100, 100),
                    eta="—",
                    done=sizeUnit(sum(Transfer.up_bytes)),
                    left=sizeUnit(Transfer.total_down_size),
                    engine="Telegram 📤",
                )

                messages = await MSG.sent_msg.reply_media_group(
                    media=media_group,
                    reply_parameters=types.ReplyParameters(message_id=MSG.sent_msg.id)
                )

                # Update the chaining message to the first of this group
                MSG.sent_msg = messages[0]
                for _media_msg in messages:
                    await _copy_to_requester_dm(_media_msg)

                # Track sent files — names only for photos that made it in,
                # otherwise the summary lists files the user never received.
                Transfer.sent_file.extend(messages)
                sent_names = [n for n in batch_names if n not in failed_photos]
                Transfer.sent_file_names.extend(sent_names)

            # Clean up uploaded files if requested
            if remove:
                for file_path in batch:
                    try:
                        if ospath.exists(file_path):
                            os.remove(file_path)
                    except OSError as e:
                        logger.warning(f"Failed to remove {file_path}: {e}")

            processed += len(batch)
            logger.info(f"Uploaded photo batch {batch_label}/{total_photos}")
            i += batch_size  # Advance to next batch only on success

        except FloodWait as e:
            logger.warning(f"Flood wait: waiting {e.value} seconds")
            await sleep(e.value)
            # Do NOT advance i — retry the same batch

        except Exception as e:
            reason = _friendly_upload_reason(e)
            logger.error("Batch photo upload error: %s (%s)", reason, type(e).__name__)
            failed_photos.extend(batch_names)
            i += batch_size  # Skip failed batch to avoid infinite loop

    if failed_photos:
        # Tell the user which photos never arrived instead of silently
        # reporting a smaller album as if it were complete.
        logger.warning("%d/%d photos failed to upload", len(failed_photos), total_photos)
        try:
            import console_api
            console_api.add_activity(
                f"❌ {len(failed_photos)} photo(s) failed to upload", "bad")
        except Exception:
            pass
        try:
            names = ", ".join(failed_photos[:5])
            more = f" (+{len(failed_photos) - 5} more)" if len(failed_photos) > 5 else ""
            await MSG.sent_msg.reply_text(
                f"<b>⚠️ {len(failed_photos)} of {total_photos} photos could not be uploaded</b>\n"
                f"<code>{names}{more}</code>\n"
                "<i>The rest of the album was delivered.</i>"
            )
        except Exception as exc:
            logger.debug("could not report photo shortfall: %s", exc)
