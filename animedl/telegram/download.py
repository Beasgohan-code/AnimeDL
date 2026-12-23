import logging
import html
from wzgram.enums import ParseMode
from wzgram import Client
from queue import Queue, Empty
from threading import Thread
import asyncio
import os
import time
from animedl.scraper.animedltv import AnimeTVDownloader
from animedl.core.utils import is_video_file
from animedl.core.images import get_random_image
from animedl.core.database import db
from config import LOG_CHANNEL
import uikit

logger = logging.getLogger(__name__)


class UploadResults(list):
    """List of uploaded messages with an optional non-fatal error detail."""

    def __init__(self, values=()):
        super().__init__(values)
        self.error = None


class EpisodeBatchResults(list):
    """List-compatible batch results with per-episode failure details."""

    def __init__(self, values=(), errors=()):
        super().__init__(values)
        self.errors = list(errors)


def batch_error_summary(errors, limit: int = 180) -> str:
    """Return a bounded, plain-text reason for a failed batch item."""
    if not errors:
        return ""
    item = errors[-1]
    if isinstance(item, dict):
        label = item.get("episode") or item.get("title") or "episode"
        quality = item.get("quality")
        detail = item.get("error") or "unknown error"
        prefix = f"{label}" + (f" [{quality}]" if quality else "")
    else:
        prefix, detail = "episode", str(item)
    text = f"{prefix}: {detail}"
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


async def schedule_deletion(client: Client, chat_id: int, message_id: int, delay: int, notify_msg_id: int = None):
    """Wait for 'delay' seconds, then delete the specified message(s)."""
    await asyncio.sleep(delay)
    try:
        await client.delete_messages(chat_id, message_id)
        if notify_msg_id:
            await client.delete_messages(chat_id, notify_msg_id)
    except Exception:
        pass


# Global semaphores to limit concurrent tasks and prevent resource conflicts
download_semaphore = asyncio.Semaphore(3)  # small instance safe: true concurrency stays bounded
upload_semaphore = asyncio.Semaphore(1)


def _make_progress_bar(percent: float, length: int = 16) -> str:
    """Generate a bounded, Richgram-compatible visual progress bar."""
    percent = uikit.clamp_percent(percent)
    return f"<code>{uikit.bar(percent, length)}</code> <b>{percent:.1f}%</b>"


def _transfer_progress(title, percent, speed, downloaded, total, *, upload=False) -> str:
    """Build one safe progress fragment for the shared download-card wrapper.

    Keeping this as a fragment (rather than a complete card) lets the existing
    Richgram/HTML delivery path add its heading and footer exactly once.
    """
    from animedl.core.progress import format_eta

    def display(value, fallback="Unknown"):
        value = str(value or "").strip()
        return fallback if not value or value == "-" else value

    eta = format_eta(speed, downloaded, total) or "Calculating…"

    # Keep an explicitly configured legacy template working for existing
    # installations.  The built-in/default path below uses the rich card.
    custom_template = os.getenv("PROGRESS_BAR")
    if custom_template:
        try:
            return custom_template.format(
                bar=_make_progress_bar(percent),
                title=uikit.esc(title or "Anime episode"),
                speed=uikit.esc(display(speed)),
                current=uikit.esc(display(downloaded)),
                total=uikit.esc(display(total)),
                eta=uikit.esc(eta),
            )
        except (KeyError, ValueError):
            pass

    label = "📤 Uploading" if upload else "📥 Downloading"
    return uikit.progress_panel(
        f"<b>{label}</b><br>{uikit.code(title or 'Anime episode')}",
        percent,
        display(speed),
        eta,
        display(downloaded),
        display(total),
    )


async def _show_download_status(client, target, text: str, *, edit: bool = True,
                                title: str = "📥 Download"):
    """Deliver a status through Richgram, with the existing HTML fallback."""
    from animedl.telegram.rich_cards import download_status_card, show_card
    return await show_card(
        client, target, download_status_card(text, title=title), edit=edit,
    )


async def run_episode_batch(client, message, episodes, quality, target_chat,
                            progress_msg=None, concurrency=2, name_override=None,
                            allow_adult=None, request_user_id=None,
                            preferred_source=None):
    """Download several episodes with bounded parallelism, preserving order.

    Two episode pipelines stay hot so the upload of one episode overlaps the
    download of the next; the global download_semaphore still caps true
    concurrency, keeping small instances safe. Returns per-episode message
    lists in INPUT order (gather preserves submission order).
    """
    sem = asyncio.Semaphore(concurrency)
    done = [0]
    ok_n = [0]
    fail_n = [0]
    total = len(episodes)
    errors = []

    async def _one(ep):
        async with sem:
            try:
                download_kwargs = {
                    "quality": quality, "chat_id": target_chat,
                    "name_override": name_override,
                }
                if allow_adult is not None:
                    download_kwargs["allow_adult"] = allow_adult
                if request_user_id is not None:
                    download_kwargs["request_user_id"] = request_user_id
                if preferred_source and preferred_source != "all":
                    download_kwargs["preferred_source"] = preferred_source
                    number = ep.get("number") or ep.get("ep_number")
                    if number is not None:
                        download_kwargs["ep_num_override"] = str(number)
                msgs, _new_status = await _handle_download(
                    client, message, ep['url'], progress_msg, **download_kwargs
                )
                detail = getattr(msgs, "error", None)
                if detail:
                    errors.append({
                        "episode": ep.get("title") or ep.get("url") or "episode",
                        "quality": quality, "error": detail,
                    })
                if msgs:
                    ok_n[0] += 1
                else:
                    fail_n[0] += 1
                    if not detail:
                        errors.append({
                            "episode": ep.get("title") or ep.get("url") or "episode",
                            "quality": quality,
                            "error": "no file was downloaded or uploaded",
                        })
            except Exception as e:
                logger.warning(f"Batch episode failed ({ep.get('title', '?')}): {e}")
                msgs = None
                fail_n[0] += 1
                errors.append({
                    "episode": ep.get("title") or ep.get("url") or "episode",
                    "quality": quality, "error": str(e) or type(e).__name__,
                })
            done[0] += 1
            if progress_msg is not None:
                try:
                    from animedl.telegram.rich_cards import progress_card, show_card
                    percent = (done[0] / total * 100) if total else 0
                    card = progress_card(
                        "📦 Batch download",
                        f"{done[0]}/{total} episode(s) done · {quality}p",
                        percent,
                        [("Quality", quality), ("Completed", f"{done[0]}/{total}")],
                    )
                    await show_card(client, progress_msg, card, edit=True)
                except Exception:
                    # Progress is best-effort; a deleted status message must
                    # never fail an otherwise successful download.
                    pass
            return msgs or []

    results = await asyncio.gather(*[_one(ep) for ep in episodes])
    return EpisodeBatchResults(results, errors), ok_n[0], fail_n[0]


async def _handle_download(client: Client, message, url, status_msg, is_playlist=False, quality="auto", chat_id=None, name_override=None, season_override=None, ep_num_override=None, allow_adult=None, request_user_id=None, preferred_source=None):
    # Enforce the private catalog gate before starting a worker thread.  The
    # route repeats the check at extraction time; this early check also covers
    # series URLs used by batch/range callers and avoids any source lookup for
    # a denied adult request.  None retains the global-switch behavior for
    # legacy callers, while an explicit False always denies adult sources.
    from animedl.scraper import catalog
    if catalog.is_adult_url(url) and not (
            catalog.adult_enabled() and (allow_adult is None or bool(allow_adult))):
        if status_msg is not None:
            try:
                await _show_download_status(
                    client, status_msg,
                    "<blockquote>🔞 <b>18+ download denied.</b><br>"
                    "Enable the owner switch and the required adult permission first.</blockquote>",
                    title="🔞 Download denied",
                )
            except Exception:
                pass
        return [], status_msg

    if chat_id is None:
        chat_id = message.chat.id if message else status_msg.chat.id

    # The user's original chat for user-side progress
    user_chat_id = message.chat.id if message else (status_msg.chat.id if status_msg else None)
    # Keep the original card when a separate log-channel status is created.
    user_status_msg = status_msg

    # Progress is always reported in LOG_CHANNEL if set, otherwise we disable progress updates to avoid spamming target chats
    progress_chat_id = int(LOG_CHANNEL) if LOG_CHANNEL else None

    # If the request didn't come from LOG_CHANNEL and LOG_CHANNEL is valid, try to create a new status message there or reuse
    if progress_chat_id and getattr(status_msg, "chat", None) and getattr(status_msg.chat, "id", None) != progress_chat_id:
        try:
            from wzgram.errors import FloodWait
            new_status_msg = await _show_download_status(
                client, progress_chat_id,
                f"<blockquote>🔄 <b>Starting download</b><br>Source: {uikit.code(url)}</blockquote>",
                edit=False, title="📥 Download started",
            )
            if new_status_msg is None:
                progress_chat_id = None
            else:
                status_msg = new_status_msg
                await asyncio.sleep(0.3)
        except FloodWait as e:
            logger.info(f"FloodWait on progress message: {e}. Suppressing.")
            progress_chat_id = None # Disable progress updates for this run if we hit floodwait
            pass
        except Exception as e:
            logger.warning(f"Failed to send status to LOG_CHANNEL: {e}")
            progress_chat_id = None
            pass

    # ── Create a user-side progress message ──
    user_progress_msg = None

    # Inform the user if the task is waiting in the queue
    if download_semaphore.locked():
        if progress_chat_id and hasattr(status_msg, "id"):
            try:
                await _show_download_status(
                    client, status_msg,
                    f"<blockquote>⏳ <b>Waiting in queue</b><br>Anime: {uikit.code(name_override or url)}<br>Quality: {uikit.code(quality)}</blockquote>",
                    title="⏳ Download queued",
                )
            except Exception:
                pass
        # user-side visibility too — they were left staring at "preparing…"
        try:
            user_status_msg = await _show_download_status(
                client, user_status_msg,
                "<blockquote>⏳ <b>Waiting in queue</b><br>Another download is running.</blockquote>",
                title="⏳ Download queued",
            ) or user_status_msg
        except Exception:
            pass

    async with download_semaphore:
        if progress_chat_id and hasattr(status_msg, "id"):
            try:
                await _show_download_status(
                    client, status_msg,
                    f"<blockquote>🔄 <b>Preparing download</b><br>Anime: {uikit.code(name_override or url)}</blockquote>",
                    title="🔄 Preparing download",
                )
            except Exception:
                pass
        try:
            user_status_msg = await _show_download_status(
                client, user_status_msg,
                f"<blockquote>🔄 <b>Preparing download</b><br>Anime: {uikit.code(name_override or url)}</blockquote>",
                title="🔄 Preparing download",
            ) or user_status_msg
        except Exception:
            pass
        return await __handle_download_internal(
            client, message, url, status_msg, is_playlist, quality, chat_id,
            progress_chat_id, name_override, season_override, ep_num_override,
            user_chat_id, user_progress_msg, allow_adult,
            user_status_msg=user_status_msg, request_user_id=request_user_id,
            **({"preferred_source": preferred_source}
               if preferred_source and preferred_source != "all" else {}),
        )


async def __handle_download_internal(client: Client, message, url, status_msg, is_playlist, quality, chat_id, progress_chat_id, name_override, season_override, ep_num_override, user_chat_id, user_progress_msg, allow_adult=None, user_status_msg=None, request_user_id=None, preferred_source=None):
    progress_q = Queue()
    upload_q = Queue()
    downloader = AnimeTVDownloader(progress_queue=progress_q,
                                   allow_adult=allow_adult)

    def download_target():
        try:
            if is_playlist and quality != "all":
                if preferred_source and preferred_source != "all":
                    result = downloader.download_all_episodes(
                        url, quality=quality, preferred_source=preferred_source,
                    )
                else:
                    result = downloader.download_all_episodes(url, quality=quality)
            else:
                download_kwargs = {
                    "quality": quality, "name_override": name_override,
                    "season_override": season_override,
                    "ep_num_override": ep_num_override,
                }
                if preferred_source and preferred_source != "all":
                    download_kwargs["preferred_source"] = preferred_source
                result = downloader.download_episode(url, **download_kwargs)
            if result is False:
                progress_q.put({"error": "Downloader did not produce a file"})
        except Exception as exc:
            # Worker-thread exceptions otherwise disappear and produce a
            # misleading generic failure.  Feed them to the async monitor.
            progress_q.put({"error": str(exc) or exc.__class__.__name__})

    thread = Thread(target=download_target)
    thread.start()

    uploaded_messages = UploadResults()
    active_uploads = [0]
    error = [None]
    if user_status_msg is None:
        user_status_msg = status_msg

    async def _edit_user_card(text: str, title: str = "📥 Transfer progress") -> None:
        """Keep the requester's card current when LOG_CHANNEL is separate."""
        nonlocal user_status_msg
        if user_status_msg is None or user_status_msg is status_msg:
            return
        try:
            updated = await _show_download_status(
                client, user_status_msg, text, title=title,
            )
            if updated is not None:
                user_status_msg = updated
        except Exception:
            pass

    async def prepare_upload(filename, title):
        """Apply only the requester's explicitly enabled media preferences.

        The legacy anime pipeline used ``thumb.jpg`` and always sent a document.
        Keep that behavior until the requester opts into the new settings.  A
        temporary scope is used because the shared leech converters read
        ``BOT``; it restores the owner's settings after every upload attempt.
        """
        legacy_thumb = "thumb.jpg" if os.path.exists("thumb.jpg") else None
        try:
            from leechbot.utility.variables import BOT
            from leechbot.utility import preferences

            requester = request_user_id
            if requester is None:
                requester = getattr(getattr(message, "from_user", None), "id", None)
            if requester is None and message is not None:
                requester = getattr(getattr(message, "chat", None), "id", None)
            # Fetch without applying first.  In particular, a user with no
            # saved document must not inherit the previous user's globals.
            saved = await preferences.load_preferences(requester, apply=False)
            personal_opt_in = preferences.media_options_requested(saved)
            global_opt_in = bool(getattr(BOT.Setting, "media_options_enabled", False))
        except Exception as exc:
            logger.debug("Optional anime media settings unavailable: %s", exc)
            return filename, legacy_thumb, html.escape(str(title), quote=False)

        if not personal_opt_in and not global_opt_in:
            return filename, legacy_thumb, html.escape(str(title), quote=False)

        async def process_with_settings(filename, title):
            from leechbot.utility.converters import videoConverter, metadataConverter
            from leechbot.utility.helper import (
                thumbMaintainer, custom_thumbnail_path, get_file_picture_mode,
            )
            from media_utils import upload_caption

            setting, options = BOT.Setting, BOT.Options
            mode = get_file_picture_mode()
            apply_options = bool(
                getattr(setting, "media_options_enabled", False)
                or getattr(setting, "metadata_enabled", False)
                or getattr(options, "metadata_enabled", False)
                or getattr(setting, "thumbnail", False)
                or mode != "Auto"
                or str(getattr(setting, "video_out", "mp4")).lower() not in ("", "mp4", "auto")
                or str(getattr(options, "video_out", "mp4")).lower() not in ("", "mp4", "auto")
            )
            if not apply_options:
                return filename, legacy_thumb, html.escape(str(title), quote=False)

            try:
                if is_video_file(filename):
                    if getattr(options, "convert_video", False):
                        filename = await videoConverter(filename, update_status=False)
                    filename = await metadataConverter(filename)

                picture_configured = mode != "Auto" or bool(getattr(setting, "thumbnail", False))
                if picture_configured:
                    if is_video_file(filename):
                        thumb_path, _ = thumbMaintainer(filename, original_name=title)
                    else:
                        thumb_path = custom_thumbnail_path()
                else:
                    thumb_path = legacy_thumb

                metadata_enabled = bool(getattr(setting, "metadata_enabled", False))
                if metadata_enabled and getattr(setting, "metadata_caption", ""):
                    caption = upload_caption(
                        filename=title,
                        title=title,
                        prefix=getattr(setting, "prefix", "") or "",
                        suffix=getattr(setting, "suffix", "") or "",
                        template=getattr(setting, "metadata_caption", ""),
                        author=getattr(setting, "metadata_author", "") or "",
                    )
                else:
                    try:
                        from config import CAPTION
                        caption = CAPTION.replace("{FORMAT}", title)
                    except Exception:
                        caption = title
                return filename, thumb_path, html.escape(str(caption), quote=False)
            except Exception as exc:
                # Optional processing must never make a valid downloaded episode
                # unsendable.  The original file remains the fallback.
                logger.warning("Anime media preparation failed; using original: %s", exc)
                return filename, legacy_thumb, html.escape(str(title), quote=False)

        if personal_opt_in:
            values = preferences.preference_values(requester, saved)
            with preferences.temporary_values(values, opt_in=True):
                return await process_with_settings(filename, title)
        # An owner explicitly enabled the shared media pipeline; retain that
        # legacy global-opt-in path without loading another user's document.
        return await process_with_settings(filename, title)

    async def do_upload(filename, title):
        last_up_time = [time.time()]
        last_up_size = [0]

        def up_cb(current, total):
            now = time.time()
            diff_time = now - last_up_time[0]
            if diff_time >= 2:
                diff_size = current - last_up_size[0]
                speed_mb = (diff_size / diff_time / 1024 / 1024)
                percent = (current / total) * 100 if total else 0.0

                def format_size(b):
                    for unit in ['B', 'KB', 'MB', 'GB']:
                        if b < 1024:
                            return f"{b:.1f} {unit}"
                        b /= 1024
                    return f"{b:.1f} TB"

                upload_q.put({
                    'uploading': {
                        'percent': round(percent, 1),
                        'speed': f"{speed_mb:.1f} MB/s",
                        'title': title,
                        'current': format_size(current),
                        'total': format_size(total)
                    }
                })
                last_up_time[0] = now
                last_up_size[0] = current

        try:
            async with upload_semaphore:
                filename, thumb_path, file_caption = await prepare_upload(filename, title)
                # Add explicit file_name so Telegram does not infer weird numeric names
                ext = os.path.splitext(filename)[1] or ".mkv"
                actual_file_name = f"{title}{ext}"

                up_msg = await client.send_document(
                    chat_id,
                    document=filename,
                    file_name=actual_file_name,
                    thumb=thumb_path,
                    caption=file_caption,
                    progress=up_cb
                )
                uploaded_messages.append(up_msg)
                upload_q.put({'uploaded': True})

                # 📨 Per-user DM copy (toggle in /settings → "DM Copy"):
                # every uploaded file is also sent to the chat that asked
                # for it, so users don't have to dig through the channel.
                try:
                    if user_chat_id and user_chat_id != chat_id:
                        from animedl.core.database import db as _db
                        if await _db.get_user_setting(0, "dm_copy", False):
                            await client.copy_message(user_chat_id, chat_id, up_msg.id)
                except Exception as _dm_err:
                    logger.warning(f"DM copy failed (user must have started the bot): {_dm_err}")

                # --- Auto-Delete Logic for User PM ---
                # Check if this is a private chat (user PM) or if we should delete in the target chat too
                async def check_and_schedule_autodel(target_id):
                    try:
                        chat = await client.get_chat(target_id)
                        if chat.type == "private":
                            autodel_time = await db.get_user_setting(0, "autodel_time", 0)
                            if autodel_time > 0:
                                mins = autodel_time // 60
                                notify_msg = await client.send_message(
                                    target_id,
                                    f"<blockquote>🗑️ <b>ᴛʜɪꜱ ғɪʟᴇ ᴡɪʟʟ ʙᴇ ᴅᴇʟᴇᴛᴇᴅ ᴀғᴛᴇʀ {mins} ᴍɪɴ ({autodel_time}ꜱ).</b>\n"
                                    "<i>ᴍᴀᴋᴇ ꜱᴜʀᴇ ᴛᴏ ꜱᴀᴠᴇ ɪᴛ ɪɴ ʏᴏᴜʀ 'ꜱᴀᴠᴇᴅ ᴍᴇꜱꜱᴀɢᴇꜱ' ɪғ ʏᴏᴜ ᴡᴀɴᴛ ᴛᴏ ᴋᴇᴇᴘ ɪᴛ!</i></blockquote>",
                                    reply_to_message_id=up_msg.id,
                                    parse_mode=ParseMode.HTML
                                )
                                asyncio.create_task(schedule_deletion(client, target_id, up_msg.id, autodel_time, notify_msg.id))
                    except Exception:
                        pass

                await check_and_schedule_autodel(chat_id)
                if user_chat_id and user_chat_id != chat_id:
                    await check_and_schedule_autodel(user_chat_id)

        except Exception as e:
            detail = f"Upload failed: {e}" if str(e) else f"Upload failed: {type(e).__name__}"
            uploaded_messages.error = detail
            if not error[0]:
                error[0] = detail
            upload_q.put({'upload_error': detail})
            try:
                target = status_msg if hasattr(status_msg, "chat") else (
                    progress_chat_id or user_chat_id or chat_id
                )
                await _show_download_status(
                    client, target,
                    f"<blockquote>❌ <b>Upload failed</b><br>{uikit.code(title)}<br>{uikit.code(str(e))}</blockquote>",
                    edit=hasattr(target, "chat"), title="⚠️ Upload failed",
                )
            except Exception:
                pass
        finally:
            active_uploads[0] -= 1
            try:
                os.unlink(filename)
            except:
                pass

    async def monitor():
        current_episode_title = "Unknown"
        last_text = ""
        last_edit_time = 0
        dl_status = {'sub': None, 'dub': None}

        while thread.is_alive() or not progress_q.empty() or not upload_q.empty() or active_uploads[0] > 0:
            text = None

            while not progress_q.empty():
                try:
                    info = progress_q.get_nowait()
                    if 'error' in info:
                        error[0] = info['error']
                        if active_uploads[0] > 0:
                            text = f"<blockquote>⚠️ **ᴅᴏᴡɴʟᴏᴀᴅ ᴇʀʀᴏʀ:** {info['error']}\n📤 ᴡᴀɪᴛɪɴɢ ғᴏʀ {active_uploads[0]} ᴜᴘʟᴏᴀᴅ(ꜱ) ᴛᴏ ғɪɴɪꜱʜ...</blockquote>"
                        continue
                    if 'status' in info:
                        text = info['status']
                    elif 'finished' in info:
                        dl_status = {'sub': None, 'dub': None}
                        filename = info['filename']
                        title = info['title']
                        current_episode_title = title
                        try:
                            import console_api
                            console_api.clear_progress()
                            console_api.add_activity(
                                f"Download complete — {title}", "ok")
                        except Exception:
                            pass
                        if is_video_file(filename):
                            active_uploads[0] += 1
                            text = f"<blockquote>📤 **ᴅᴏᴡɴʟᴏᴀᴅ ᴄᴏᴍᴘʟᴇᴛᴇ!**\nꜱᴛᴀʀᴛɪɴɢ ᴜᴘʟᴏᴀᴅ: {title}...</blockquote>"
                            task = asyncio.create_task(do_upload(filename, title))
                            task.set_name(f"upload_{title}")
                    elif 'percent' in info:
                        dl_type = info.get('type', 'sub')
                        dl_status[dl_type] = info
                        current_episode_title = info.get('title', current_episode_title)

                        primary = dl_status['sub'] or dl_status['dub']
                        if primary:
                            try:
                                pct = float(str(primary['percent']).replace('%', ''))
                            except:
                                pct = 0

                            # Publish live progress to the web console
                            try:
                                import console_api
                                console_api.set_progress(
                                    percent=pct,
                                    speed=str(primary.get("speed") or ""),
                                    downloaded=str(primary.get("downloaded") or ""),
                                    total=str(primary.get("total") or ""),
                                    engine="N_m3u8DL-RE", name=current_episode_title,
                                )
                            except Exception:
                                pass

                            # Use the same bounded fragment for the requester
                            # and LOG_CHANNEL; no nested legacy template/card.
                            text = _transfer_progress(
                                current_episode_title,
                                pct,
                                primary.get("speed"),
                                primary.get("downloaded"),
                                primary.get("total"),
                            )
                except Empty:
                    break

            # A provider can report a failed quality and then finish another
            # one (notably for quality=all).  Keep monitoring while the worker
            # is alive so that later finished/upload events are not lost.
            if (error[0] and not thread.is_alive()
                    and active_uploads[0] <= 0 and progress_q.empty()
                    and upload_q.empty()):
                break

            while not upload_q.empty():
                try:
                    info = upload_q.get_nowait()
                    if 'uploaded' in info:
                        text = f"<blockquote>📤 **ᴜᴘʟᴏᴀᴅᴇᴅ {len(uploaded_messages)} ᴇᴘɪꜱᴏᴅᴇ(ꜱ)**\nᴡᴀɪᴛɪɴɢ ғᴏʀ ɴᴇxᴛ...</blockquote>"
                    elif 'uploading' in info:
                        up = info['uploading']
                        text = _transfer_progress(
                            up.get('title'), up.get('percent'), up.get('speed'),
                            up.get('current'), up.get('total'), upload=True,
                        )
                    elif 'upload_error' in info:
                        text = f"<blockquote>⚠️ ᴜᴘʟᴏᴀᴅ ᴇʀʀᴏʀ: {info['upload_error']}</blockquote>"
                except Empty:
                    break

            if text:
                text = uikit.neutralize_engines(text)
            now = time.time()
            if (user_status_msg is not status_msg and text
                    and text != last_text and (now - last_edit_time) > 2.5):
                await _edit_user_card(text)

            # Update LOG_CHANNEL through the same rich delivery path as the
            # user's card.  Engine diagnostics remain in console_api only.
            if progress_chat_id and hasattr(status_msg, "id") and text and text != last_text and (now - last_edit_time) > 2.5:
                try:
                    await _show_download_status(
                        client, status_msg, text, title="📥 Transfer progress"
                    )
                    last_text = text
                    last_edit_time = now
                except Exception:
                    pass
            # With no LOG_CHANNEL (the default) there is no progress chat, and
            # the user used to be left staring at "preparing…" for the whole
            # download with no updates at all. Drive their own card instead.
            elif not progress_chat_id and text and text != last_text and (now - last_edit_time) > 2.5:
                try:
                    await _show_download_status(
                        client, status_msg, text, title="📥 Transfer progress"
                    )
                    last_text = text
                    last_edit_time = now
                except Exception:
                    pass

            await asyncio.sleep(0.5)
        thread.join()

    await monitor()

    if error[0] and not uploaded_messages.error:
        uploaded_messages.error = error[0]
    if not uploaded_messages and not error[0]:
        error[0] = "No file was downloaded or uploaded."
        uploaded_messages.error = error[0]

    # ── Final status updates ──

    async def _finish(text: str) -> None:
        """Write the final state to the log channel AND the user's own card.

        The user's card was only ever touched inside `if progress_chat_id`,
        so on a default install (no LOG_CHANNEL) it never resolved: the user
        kept seeing "preparing…" even after a fully successful download.
        """
        text = uikit.neutralize_engines(text)
        if progress_chat_id and hasattr(status_msg, "id"):
            try:
                await _show_download_status(
                    client, status_msg, text, title="📥 Download complete"
                )
            except Exception:
                pass
        await _edit_user_card(text, title="📥 Download complete")
        try:
            from animedl.telegram.rich_cards import download_status_card, show_card
            updated = await show_card(
                client, status_msg, download_status_card(text), edit=True
            )
            if updated is None:
                # Keep a direct classic fallback for older message shims and
                # clients without Richgram support.
                await status_msg.edit_text(text, parse_mode=ParseMode.HTML)
        except Exception:
            pass

    if hasattr(status_msg, "id"):
        if uploaded_messages:
            unit = 'episode(s)' if is_playlist else 'file(s)'
            unit_sc = unit
            suffix = ""
            if error[0]:
                suffix = f"\n⚠️ ɴᴏᴛᴇ: ᴅᴏᴡɴʟᴏᴀᴅ ʜᴀᴅ ᴇʀʀᴏʀꜱ ʙᴜᴛ {len(uploaded_messages)} {unit_sc} ᴡᴇʀᴇ ꜱᴀᴠᴇᴅ."
            await _finish(
                f"<blockquote>✅ **ᴅᴏᴡɴʟᴏᴀᴅ & ᴜᴘʟᴏᴀᴅ ᴄᴏᴍᴘʟᴇᴛᴇ!**\nᴜᴘʟᴏᴀᴅᴇᴅ {len(uploaded_messages)} {unit_sc} ꜱᴜᴄᴄᴇꜱꜱғᴜʟʟʏ.{suffix}</blockquote>"
            )
        elif error[0]:
            await _finish(
                f"<blockquote>❌ ᴅᴏᴡɴʟᴏᴀᴅ ᴇʀʀᴏʀ: {error[0]}</blockquote>"
            )
        else:
            await _finish(
                "<blockquote>❌ ɴᴏ ғɪʟᴇꜱ ᴡᴇʀᴇ ꜱᴜᴄᴄᴇꜱꜱғᴜʟʟʏ ᴜᴘʟᴏᴀᴅᴇᴅ.</blockquote>"
            )

    return uploaded_messages, status_msg
