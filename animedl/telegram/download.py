import logging
import html
from wzgram.enums import ParseMode
from wzgram import Client
import secrets
import threading
from queue import Queue, Empty
from threading import Thread
import asyncio
import os
import time
from contextvars import ContextVar
from pathlib import Path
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


class DownloadCancelled(BaseException):
    """Stops a cancelled transfer.

    Derives from BaseException so the many ``except Exception`` fallbacks in the
    provider and downloader code cannot swallow it and try another source.
    """


_LIVE_TITLE = "📥 Downloading…"
_CANCEL_REGISTRY: dict = {}


def _register_cancel(user_id):
    """Create a cancel token for one live transfer card."""
    token = secrets.token_hex(4)
    event = threading.Event()
    _CANCEL_REGISTRY[token] = {"event": event, "user": user_id}
    return token, event


def _unregister_cancel(token) -> None:
    _CANCEL_REGISTRY.pop(token, None)


def request_cancel(token, user_id) -> str:
    """Request cancellation; returns ``ok``, ``forbidden`` or ``gone``."""
    entry = _CANCEL_REGISTRY.get(str(token or ""))
    if entry is None:
        return "gone"
    if user_id is not None and entry.get("user") not in (None, user_id):
        return "forbidden"
    entry["event"].set()
    return "ok"


def cancel_keyboard(token):
    """The ❌ Cancel button attached to the live Downloading card."""
    from animedl import ui
    return ui.kb([ui.btn("Cancel", f"dl_cancel_{token}", icon="❌", color="danger")])


class _ErrorReportingQueue(Queue):
    """Progress queue that remembers every error reported by the worker.

    Providers report precise failures (for example "No stream available") and
    then return ``False``.  The caller used to add a generic error afterwards,
    which replaced the precise reason shown to the user.
    """

    def __init__(self, cancel_event=None):
        super().__init__()
        self.errors = []
        self.cancel_event = cancel_event

    def put(self, item, block=True, timeout=None):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise DownloadCancelled()
        if isinstance(item, dict) and item.get("error"):
            self.errors.append(str(item["error"]))
        super().put(item, block, timeout)


class EpisodeBatchResults(list):
    """List-compatible batch results with errors and shared UI state."""

    def __init__(self, values=(), errors=(), progress_state=None):
        super().__init__(values)
        self.errors = list(errors)
        self.progress_state = progress_state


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
_ACTIVE_PROGRESS_STATE = ContextVar("animedl_active_progress_state", default=None)


def _message_key(target):
    """Return Telegram's stable identity, rather than a Python object id."""
    chat = getattr(target, "chat", None)
    chat_id = getattr(chat, "id", None)
    message_id = getattr(target, "id", None)
    if chat_id is not None and message_id is not None:
        return ("message", chat_id, message_id)
    if isinstance(target, int):
        return ("chat", target)
    return ("object", id(target))


def _same_message(left, right) -> bool:
    if left is right:
        return True
    left_key, right_key = _message_key(left), _message_key(right)
    return (
        left_key[0] in ("message", "chat")
        and left_key[0] == right_key[0]
        and left_key == right_key
    )


class _ProgressState:
    """Serialize and throttle all writers of one transfer's status cards.

    A batch shares one state between its episode workers.  Telegram message
    objects can be recreated by a client after an edit, so identity is based on
    ``chat.id`` and ``message.id`` instead of Python object identity.
    """

    def __init__(self, status_msg, user_status_msg=None, *, progress_chat_id=None):
        self.status_msg = status_msg
        self.user_status_msg = user_status_msg if user_status_msg is not None else status_msg
        self.progress_chat_id = progress_chat_id
        self.log_attempted = False
        self.log_disabled = False
        self.shared = False
        self.last_updates = {}
        self.lock = asyncio.Lock()

    def targets(self):
        primary = self.status_msg
        user = self.user_status_msg
        if primary is None and user is None:
            return []
        if user is None or _same_message(primary, user):
            return [("status", primary)]
        return [("status", primary), ("user", user)]

    async def publish(self, client, text: str, *, title=_LIVE_TITLE, force=False, rendered=False, markup=None):
        """Publish one fragment/card to each distinct card, with throttling."""
        if not text:
            return
        async with self.lock:
            for slot, target in self.targets():
                if target is None:
                    continue
                key = _message_key(target)
                previous_text, previous_time, previous_title = self.last_updates.get(
                    key, (None, 0.0, ""),
                )
                now = time.time()
                first_live_update = (
                    title == _LIVE_TITLE and previous_title != title
                )
                # In a batch, a worker's setup or aggregate fragment must not
                # overwrite another worker's active percentage card.  The
                # aggregate final card uses force/rendered and still wins.
                if (
                    self.shared and not force and not rendered
                    and previous_title == _LIVE_TITLE
                    and title != _LIVE_TITLE
                ):
                    continue
                if not force and not first_live_update and (
                    text == previous_text or now - previous_time <= 2.5
                ):
                    continue
                try:
                    if rendered:
                        from animedl.telegram.rich_cards import show_card
                        updated = await show_card(
                            client, target, text, markup, edit=hasattr(target, "chat"),
                        )
                    else:
                        updated = await _show_download_status(
                            client, target, text, title=title,
                            edit=hasattr(target, "chat"),
                        )
                    if updated is not None:
                        same_as_primary = _same_message(target, self.status_msg)
                        same_as_user = _same_message(target, self.user_status_msg)
                        if slot == "status" or same_as_primary:
                            self.status_msg = updated
                        if slot == "user" or same_as_user:
                            self.user_status_msg = updated
                    # Record attempts as well as successful edits.  This avoids
                    # hammering Telegram when a deleted/unsupported card fails.
                    self.last_updates[key] = (text, time.time(), title)
                except Exception as exc:
                    logger.debug("Transfer status update failed: %s", exc)
                    self.last_updates[key] = (text, time.time(), title)


def _make_progress_bar(percent: float, length: int = 16) -> str:
    """Generate a bounded, Richgram-compatible visual progress bar."""
    percent = uikit.clamp_percent(percent)
    return f"<code>{uikit.bar(percent, length)}</code> <b>{percent:.1f}%</b>"


class _LiveCard(str):
    """A complete, pre-rendered live transfer card (not wrapped in a panel)."""

    upload = False
    cancellable = False


def name_hint_for(url) -> str:
    """Readable card title for a URL when no episode name is known yet."""
    value = str(url or "").strip()
    return value if value and not value.startswith(("http://", "https://")) else "Anime episode"


def _live_bar(percent: float, length: int = 20) -> str:
    """Return a box bar such as ``[■■■□□□]`` for live transfer cards."""
    percent = uikit.clamp_percent(percent)
    filled = int(round(percent / 100 * length))
    filled = max(0, min(length, filled))
    return "[" + "■" * filled + "□" * (length - filled) + "]"


def _transfer_progress(title, percent, speed, downloaded, total, *, upload=False,
                       note: str = "", cancellable: bool = False) -> str:
    """Build the live download/upload card.

    Layout: heading, file name, box progress bar with percentage, transferred
    size, then speed and ETA on one line.  Returned as a complete card (see
    :class:`_LiveCard`) so it is not nested inside another panel.
    """
    from animedl.core.progress import format_eta

    def display(value, fallback="—"):
        value = str(value or "").strip()
        return fallback if not value or value == "-" else value

    speed_text = display(speed)
    computed_eta = format_eta(speed, downloaded, total)
    if computed_eta:
        eta = computed_eta
    elif speed_text not in ("—", "0 MB/s", "0 B/s"):
        eta = "Calculating…"
    else:
        eta = "—"

    # Keep an explicitly configured legacy template working for existing
    # installations.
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

    pct = uikit.clamp_percent(percent)
    finished_no_stats = upload and pct >= 99.5 and speed_text in ("—", "0 MB/s", "0 B/s")
    if finished_no_stats:
        heading = "✅ Upload complete"
    else:
        heading = "📤 Uploading…" if upload else _LIVE_TITLE
    raw_done = display(downloaded, "")
    raw_total = display(total, "")
    if raw_done and raw_total:
        size = f"{raw_done} / {raw_total}"
    elif raw_done:
        size = raw_done
    elif raw_total:
        size = f"— / {raw_total}"
    else:
        size = "—"
    lines = [
        f"<b>{heading}</b>",
        "",
        f"📄 {uikit.esc(title or 'Anime episode')}",
        "",
        f"<code>{_live_bar(pct)}</code> <b>{pct:.1f}%</b>",
    ]
    if finished_no_stats:
        lines += ["", f"💾 {uikit.esc(size)}"]
    else:
        lines += [
            "",
            f"💾 {uikit.esc(size)}",
            f"⚡ {uikit.esc(speed_text)} · ⏳ {uikit.esc(eta)}",
        ]
    if note:
        lines += ["", f"<i>{uikit.esc(uikit.neutralize_engines(note))}</i>"]
    card = _LiveCard(uikit.clamp_html("\n".join(lines)))
    card.upload = bool(upload)
    card.cancellable = bool(cancellable and not upload)
    return card


async def _show_download_status(client, target, text: str, *, edit: bool = True,
                                title: str = "📥 Download"):
    """Deliver a status through Richgram, with the existing HTML fallback."""
    from animedl.telegram.rich_cards import download_status_card, show_card
    return await show_card(
        client, target, download_status_card(text, title=title), edit=edit,
    )


async def _materialize_thumbnail(value):
    """Turn a provider cover into a local image without using stock art."""
    if not value:
        return None
    if isinstance(value, (str, os.PathLike)) and os.path.isfile(value):
        return str(value)
    from animedl.core.images import download_image, safe_image_url

    source = safe_image_url(value)
    if not source:
        return None
    return await asyncio.to_thread(download_image, source)


async def _remux_video(filename: str, target: str) -> str:
    """Remux to the requested container without changing the video quality.

    The original remains in place when ffmpeg is unavailable or the remux
    fails.  Callers therefore never rename an MKV/TS body to ``.mp4`` merely
    to make Telegram accept it.
    """
    from media_utils import normalize_output_format

    target = normalize_output_format(target)
    source = Path(filename)
    if source.suffix.lower() == f".{target}":
        return str(source)
    try:
        from anime_sources.subtitles import find_ffmpeg
        executable = find_ffmpeg()
    except Exception:
        executable = None
    if not executable:
        return str(source)

    import subprocess
    import tempfile
    import uuid

    output = None
    try:
        fd, output = tempfile.mkstemp(
            prefix=f".anime-remux-{uuid.uuid4().hex[:8]}-",
            suffix=f".{target}", dir=str(source.parent),
        )
        os.close(fd)
        if target == "mp4":
            # H.264/AAC is the interoperable MP4 path.  Audio is the only
            # stream re-encoded; video and any available audio are preserved
            # whenever ffmpeg can copy them.
            command = [
                executable, "-y", "-loglevel", "error", "-i", str(source),
                "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy",
                "-c:a", "aac", "-bsf:a", "aac_adtstoasc",
                "-movflags", "+faststart", output,
            ]
        else:
            command = [
                executable, "-y", "-loglevel", "error", "-i", str(source),
                "-map", "0", "-c", "copy", output,
            ]
        result = await asyncio.to_thread(
            subprocess.run, command, capture_output=True, text=True,
            timeout=180, check=False,
        )
        if (
            getattr(result, "returncode", 1) == 0
            and os.path.isfile(output) and os.path.getsize(output) > 0
        ):
            return output
        detail = getattr(result, "stderr", "") or ""
        logger.debug("Anime container remux failed: %s", str(detail)[-300:])
    except Exception as exc:
        logger.debug("Anime container remux unavailable: %s", exc)
    if output:
        try:
            os.unlink(output)
        except OSError:
            pass
    return str(source)


async def _ensure_log_status(state, client, url):
    """Create the optional log-channel card once for a download or batch."""
    if not state.progress_chat_id or state.log_disabled:
        return state.status_msg
    async with state.lock:
        # Recheck after waiting: another batch worker may have completed setup.
        if not state.progress_chat_id or state.log_disabled or state.log_attempted:
            return state.status_msg
        state.log_attempted = True
        original = state.status_msg
        configured_chat = state.progress_chat_id
        if getattr(getattr(original, "chat", None), "id", None) == configured_chat:
            return original
        try:
            from wzgram.errors import FloodWait
            from animedl.telegram.rich_cards import show_card
            new_status = await show_card(
                client, configured_chat,
                _transfer_progress(name_hint_for(url), 0, None, None, None,
                                   note="Starting download"),
                edit=False,
            )
            if new_status is None:
                state.log_disabled = True
                state.progress_chat_id = None
                return original
            state.status_msg = new_status
            await asyncio.sleep(0.3)
            return new_status
        except FloodWait as exc:
            logger.info("FloodWait on progress message: %s. Suppressing.", exc)
        except Exception as exc:
            logger.warning("Failed to send status to LOG_CHANNEL: %s", exc)
        state.log_disabled = True
        state.progress_chat_id = None
        return original


async def show_batch_status(client, results, target, card):
    """Publish a batch's aggregate card through its shared status coordinator."""
    state = getattr(results, "progress_state", None)
    if state is not None and state.targets():
        await state.publish(client, card, force=True, rendered=True)
        return state.status_msg
    from animedl.telegram.rich_cards import show_card
    return await show_card(client, target, card, edit=True)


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
    progress_state = (
        _ProgressState(
            progress_msg, progress_msg,
            progress_chat_id=int(LOG_CHANNEL) if LOG_CHANNEL else None,
        )
        if progress_msg is not None else None
    )
    if progress_state is not None:
        progress_state.shared = True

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
                token = (
                    _ACTIVE_PROGRESS_STATE.set(progress_state)
                    if progress_state is not None else None
                )
                try:
                    msgs, _new_status = await _handle_download(
                        client, message, ep['url'], progress_msg,
                        thumbnail=ep.get("thumbnail") or ep.get("cover") or "",
                        **download_kwargs
                    )
                finally:
                    if token is not None:
                        _ACTIVE_PROGRESS_STATE.reset(token)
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
            if progress_state is not None:
                # Use the same card and coordinator as the episode workers.
                # A separate progress_card here used to overwrite the live
                # transfer card and produced competing rich-message updates.
                percent = (done[0] / total * 100) if total else 0
                card = _transfer_progress(
                    f"Batch {done[0]}/{total} · {quality}", percent,
                    None, None, None,
                    note=f"{done[0]}/{total} episode(s) done",
                )
                await progress_state.publish(
                    client, card, title=_LIVE_TITLE, rendered=True,
                )
            return msgs or []

    results = await asyncio.gather(*[_one(ep) for ep in episodes])
    return EpisodeBatchResults(results, errors, progress_state), ok_n[0], fail_n[0]


async def _handle_download(client: Client, message, url, status_msg, is_playlist=False, quality="auto", chat_id=None, name_override=None, season_override=None, ep_num_override=None, allow_adult=None, request_user_id=None, preferred_source=None, progress_state=None, thumbnail=None):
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

    # The user's original chat for user-side progress.  Keep one coordinator
    # for the requester and, when configured, the separate log-channel card.
    user_chat_id = message.chat.id if message else (status_msg.chat.id if status_msg else None)
    if progress_state is None:
        progress_state = _ACTIVE_PROGRESS_STATE.get()
    if progress_state is None:
        progress_state = _ProgressState(
            status_msg, status_msg,
            progress_chat_id=int(LOG_CHANNEL) if LOG_CHANNEL else None,
        )
    await _ensure_log_status(progress_state, client, url)
    status_msg = progress_state.status_msg
    user_status_msg = progress_state.user_status_msg
    progress_chat_id = progress_state.progress_chat_id

    # ── Create a user-side progress message ──
    user_progress_msg = None

    # Inform the user if the task is waiting in the queue.  Both the requester
    # and an optional log card go through the same coordinator.
    if download_semaphore.locked():
        await progress_state.publish(
            client,
            _transfer_progress(name_override or "Anime episode", 0, None, None, None,
                               note="Waiting in queue"),
            title="Queued", rendered=True,
        )

    async with download_semaphore:
        await progress_state.publish(
            client,
            _transfer_progress(name_override or "Anime episode", 0, None, None, None,
                               note="Preparing…"),
            title="Preparing", rendered=True,
        )
        status_msg = progress_state.status_msg
        user_status_msg = progress_state.user_status_msg
        token = _ACTIVE_PROGRESS_STATE.set(progress_state)
        try:
            return await __handle_download_internal(
                client, message, url, status_msg, is_playlist, quality, chat_id,
                progress_chat_id, name_override, season_override, ep_num_override,
                user_chat_id, user_progress_msg, allow_adult,
                user_status_msg=user_status_msg, request_user_id=request_user_id,
                thumbnail=thumbnail,
                **({"preferred_source": preferred_source}
                   if preferred_source and preferred_source != "all" else {}),
            )
        finally:
            _ACTIVE_PROGRESS_STATE.reset(token)


async def __handle_download_internal(client: Client, message, url, status_msg, is_playlist, quality, chat_id, progress_chat_id, name_override, season_override, ep_num_override, user_chat_id, user_progress_msg, allow_adult=None, user_status_msg=None, request_user_id=None, preferred_source=None, progress_state=None, thumbnail=None):
    if progress_state is None:
        progress_state = _ACTIVE_PROGRESS_STATE.get()
    if progress_state is None:
        progress_state = _ProgressState(
            status_msg, user_status_msg, progress_chat_id=progress_chat_id,
        )
    status_msg = progress_state.status_msg
    user_status_msg = progress_state.user_status_msg
    cancel_token, cancel_event = _register_cancel(request_user_id)
    cancelled = [False]
    progress_q = _ErrorReportingQueue(cancel_event)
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
            if result is False and not progress_q.errors and not cancel_event.is_set():
                # Only fall back to the generic message when the provider did
                # not already explain why nothing was produced.  Otherwise the
                # generic text overwrote the real reason in the user's batch.
                progress_q.put({"error": "Downloader did not produce a file"})
        except DownloadCancelled:
            cancelled[0] = True
        except Exception as exc:
            # Worker-thread exceptions otherwise disappear and produce a
            # misleading generic failure.  Feed them to the async monitor.
            progress_q.put({"error": str(exc) or exc.__class__.__name__})
        finally:
            _unregister_cancel(cancel_token)

    thread = Thread(target=download_target)
    thread.start()

    uploaded_messages = UploadResults()
    active_uploads = [0]
    error = [None]
    async def _publish(text: str, title: str = _LIVE_TITLE, *, force=False, rendered=False, markup=None) -> None:
        """Update each distinct card once, with independent throttling."""
        nonlocal status_msg, user_status_msg
        await progress_state.publish(
            client, text, title=title, force=force, rendered=rendered, markup=markup,
        )
        status_msg = progress_state.status_msg
        user_status_msg = progress_state.user_status_msg

    async def prepare_upload(filename, title, cover=""):
        """Prepare the actual episode for the requester's media preferences.

        The old anime path always used ``send_document`` and had a static
        placeholder image.  Media preferences now have a
        meaningful default (video where Telegram supports it), while a saved
        document choice and MKV output remain explicit.  ``BOT`` is scoped and
        restored because the shared converters read its global classes.
        """
        from leechbot.utility.variables import BOT
        from leechbot.utility import preferences
        from media_utils import (
            normalize_output_format, normalize_picture_mode, upload_caption,
        )

        requester = request_user_id
        if requester is None:
            requester = getattr(getattr(message, "from_user", None), "id", None)
        if requester is None and message is not None:
            requester = getattr(getattr(message, "chat", None), "id", None)
        try:
            saved = await preferences.load_preferences(requester, apply=False)
        except Exception as exc:
            logger.debug("Could not load anime media preferences: %s", exc)
            saved = {}

        # An explicitly enabled owner pipeline is a compatibility fallback for
        # old global settings.  Otherwise each request starts from its own
        # saved values merged with defaults, never another user's globals.
        if not saved and bool(getattr(BOT.Setting, "media_options_enabled", False)):
            global_values = {
                name: getattr(BOT.Setting, name, default)
                for name, default in preferences.DEFAULTS.items()
            }
            values = preferences.preference_values(requester, global_values)
        else:
            values = preferences.preference_values(requester, saved)

        original_filename = str(filename)
        cleanup = {original_filename}

        def enabled(value):
            return value is True or str(value or "").strip().lower() in {
                "1", "true", "yes", "on", "enabled",
            }

        def result(path, thumb, caption, media, cleanup_paths):
            return {
                "filename": str(path),
                "thumb": thumb,
                "caption": html.escape(str(caption), quote=False),
                "mode": media,
                "cleanup": set(cleanup_paths),
            }

        async def process_with_settings():
            from leechbot.utility.converters import videoConverter, metadataConverter
            from leechbot.utility.helper import custom_thumbnail_path
            from animedl.core.images import (
                extract_video_frame, probe_video,
            )

            current = original_filename
            target_format = normalize_output_format(values.get("video_out"))
            picture_mode = normalize_picture_mode(values.get("file_picture_mode"))
            requested_mode = (
                "document"
                if str(values.get("stream_upload", "media")).strip().lower() == "document"
                else "media"
            )
            video = is_video_file(current)
            info = (
                await asyncio.to_thread(probe_video, current)
                if video else {"duration": 0, "width": 0, "height": 0}
            )
            try:
                if video and enabled(values.get("convert_video")):
                    current = await videoConverter(current, update_status=False)
                    cleanup.add(current)
                    # videoConverter is the high-quality general converter;
                    # this final check guarantees that a failed/legacy
                    # conversion cannot leave an MKV labelled as MP4.
                    if Path(current).suffix.lower() != f".{target_format}":
                        current = await _remux_video(current, target_format)
                        cleanup.add(current)
                if video and enabled(values.get("metadata_enabled")):
                    current = await metadataConverter(current)
                    cleanup.add(current)
                video = is_video_file(current)
                if video:
                    info = await asyncio.to_thread(probe_video, current)

                custom = custom_thumbnail_path() if picture_mode != "Off" else None
                thumb_path = custom if picture_mode in ("Auto", "Custom") else None
                if picture_mode == "Auto" and not thumb_path:
                    if video:
                        thumb_path = await asyncio.to_thread(
                            extract_video_frame, current,
                            duration=info.get("duration", 0),
                        )
                        if thumb_path:
                            cleanup.add(thumb_path)
                    if not thumb_path and cover:
                        thumb_path = await _materialize_thumbnail(cover)
                        # A local provider asset is not ours to delete; a
                        # downloaded temporary image is.
                        if thumb_path and thumb_path != str(cover):
                            cleanup.add(thumb_path)

                metadata_enabled = enabled(values.get("metadata_enabled"))
                if metadata_enabled and values.get("metadata_caption"):
                    caption = upload_caption(
                        filename=title,
                        title=title,
                        prefix=values.get("prefix", "") or "",
                        suffix=values.get("suffix", "") or "",
                        template=values.get("metadata_caption", ""),
                        author=values.get("metadata_author", "") or "",
                    )
                else:
                    try:
                        from config import CAPTION
                        caption = CAPTION.replace("{FORMAT}", title)
                    except Exception:
                        caption = title
                return result(
                    current, thumb_path, caption, requested_mode, cleanup,
                ) | {
                    "duration": info.get("duration", 0),
                    "width": info.get("width", 0),
                    "height": info.get("height", 0),
                }
            except Exception as exc:
                # Conversion, metadata, CDN, and frame extraction are all
                # optional.  Deliver an existing original rather than losing
                # an otherwise valid episode because one preference failed.
                logger.warning("Anime media preparation failed; using original: %s", exc)
                fallback = current if os.path.isfile(current) else original_filename
                cleanup.add(fallback)
                fallback_thumb = None
                try:
                    if is_video_file(fallback):
                        fallback_thumb = await asyncio.to_thread(
                            extract_video_frame, fallback,
                        )
                        if fallback_thumb:
                            cleanup.add(fallback_thumb)
                except Exception:
                    fallback_thumb = None
                return result(
                    fallback, fallback_thumb, title, requested_mode, cleanup,
                ) | {"duration": 0, "width": 0, "height": 0}

        try:
            with preferences.temporary_values(values, opt_in=True):
                return await process_with_settings()
        except Exception as exc:
            # Import/converter failures are optional too.  Do not turn a
            # successfully downloaded episode into a failed Telegram task.
            logger.warning("Anime media setup failed; using original: %s", exc)
            fallback = original_filename
            if not os.path.isfile(fallback):
                fallback = next(
                    (path for path in cleanup if path != original_filename and os.path.isfile(path)),
                    original_filename,
                )
            requested_mode = (
                "document"
                if str(values.get("stream_upload", "media")).strip().lower() == "document"
                else "media"
            )
            return {
                "filename": fallback,
                "thumb": None,
                "caption": html.escape(str(title), quote=False),
                "mode": requested_mode,
                "cleanup": cleanup | {fallback},
                "duration": 0, "width": 0, "height": 0,
            }

    async def do_upload(filename, title, cover=""):
        original_filename = str(filename)
        prepared_cleanup = set()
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
                prepared = await prepare_upload(filename, title, cover)
                filename = prepared["filename"]
                thumb_path = prepared.get("thumb")
                file_caption = prepared["caption"]
                prepared_cleanup = set(prepared.get("cleanup") or ())
                prepared_cleanup.add(original_filename)
                # Add explicit file_name so Telegram does not infer weird numeric names.
                ext = os.path.splitext(filename)[1] or ".mkv"
                actual_file_name = f"{title}{ext}"
                # Telegram's native video message is an MP4 delivery format.
                # MKV and every other container stay documents; if a requested
                # MP4 conversion was unavailable, never relabel the bytes.
                send_as_video = (
                    prepared.get("mode") == "media"
                    and Path(filename).suffix.lower() == ".mp4"
                    and is_video_file(filename)
                )
                if send_as_video:
                    try:
                        up_msg = await client.send_video(
                            chat_id,
                            video=filename,
                            file_name=actual_file_name,
                            thumb=thumb_path,
                            caption=file_caption,
                            duration=prepared.get("duration", 0),
                            width=prepared.get("width", 0),
                            height=prepared.get("height", 0),
                            supports_streaming=True,
                            progress=up_cb,
                        )
                    except Exception as exc:
                        # Some Telegram clients reject a codec even with an
                        # .mp4 suffix.  A document is a safe final fallback.
                        logger.warning("Anime video upload rejected; using document: %s", exc)
                        up_msg = await client.send_document(
                            chat_id,
                            document=filename,
                            file_name=actual_file_name,
                            thumb=thumb_path,
                            caption=file_caption,
                            force_document=True,
                            progress=up_cb,
                        )
                else:
                    up_msg = await client.send_document(
                        chat_id,
                        document=filename,
                        file_name=actual_file_name,
                        thumb=thumb_path,
                        caption=file_caption,
                        force_document=True,
                        progress=up_cb,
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
            await _publish(
                f"<blockquote>❌ <b>Upload failed</b><br>{uikit.code(title)}<br>{uikit.code(str(e))}</blockquote>",
                title="⚠️ Upload failed", force=True,
            )
        finally:
            active_uploads[0] -= 1
            for temporary in {original_filename, filename, *prepared_cleanup}:
                if not temporary:
                    continue
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    async def monitor():
        current_episode_title = "Unknown"
        dl_status = {'sub': None, 'dub': None}

        while thread.is_alive() or not progress_q.empty() or not upload_q.empty() or active_uploads[0] > 0:
            text = None

            while not progress_q.empty():
                try:
                    info = progress_q.get_nowait()
                    if 'error' in info:
                        error[0] = info['error']
                        if active_uploads[0] > 0:
                            text = f"<blockquote>⚠️ <b>ᴅᴏᴡɴʟᴏᴀᴅ ᴇʀʀᴏʀ:</b> {uikit.esc(info['error'])}\n📤 ᴡᴀɪᴛɪɴɢ ғᴏʀ {active_uploads[0]} ᴜᴘʟᴏᴀᴅ(ꜱ) ᴛᴏ ғɪɴɪꜱʜ...</blockquote>"
                        continue
                    if 'status' in info:
                        text = info['status']
                    elif 'finished' in info:
                        dl_status = {'sub': None, 'dub': None}
                        filename = info['filename']
                        title = info['title']
                        episode_thumbnail = info.get('thumbnail') or info.get('cover') or thumbnail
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
                            text = f"<blockquote>📤 <b>ᴅᴏᴡɴʟᴏᴀᴅ ᴄᴏᴍᴘʟᴇᴛᴇ!</b>\nꜱᴛᴀʀᴛɪɴɢ ᴜᴘʟᴏᴀᴅ: {uikit.esc(title)}...</blockquote>"
                            task = asyncio.create_task(do_upload(filename, title, episode_thumbnail))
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
                                from animedl.core.progress import format_eta
                                import console_api
                                console_api.set_progress(
                                    percent=pct,
                                    speed=str(primary.get("speed") or ""),
                                    eta=format_eta(primary.get("speed"), primary.get("downloaded"),
                                                   primary.get("total")),
                                    downloaded=str(primary.get("downloaded") or ""),
                                    total=str(primary.get("total") or ""),
                                    engine="transfer", name=current_episode_title,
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
                                cancellable=True,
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
                        text = f"<blockquote>📤 <b>ᴜᴘʟᴏᴀᴅᴇᴅ {len(uploaded_messages)} ᴇᴘɪꜱᴏᴅᴇ(ꜱ)</b>\nᴡᴀɪᴛɪɴɢ ғᴏʀ ɴᴇxᴛ...</blockquote>"
                    elif 'uploading' in info:
                        up = info['uploading']
                        try:
                            from animedl.core.progress import format_eta
                            import console_api
                            console_api.set_progress(
                                percent=up.get('percent'), speed=up.get('speed') or "",
                                eta=format_eta(up.get('speed'), up.get('current'), up.get('total')),
                                downloaded=up.get('current') or "", total=up.get('total') or "",
                                engine="upload", name=up.get('title') or current_episode_title,
                            )
                        except Exception:
                            pass
                        text = _transfer_progress(
                            up.get('title'), up.get('percent'), up.get('speed'),
                            up.get('current'), up.get('total'), upload=True,
                        )
                    elif 'upload_error' in info:
                        text = f"<blockquote>⚠️ ᴜᴘʟᴏᴀᴅ ᴇʀʀᴏʀ: {uikit.esc(info['upload_error'])}</blockquote>"
                except Empty:
                    break

            if text:
                live_card = isinstance(text, _LiveCard)
                is_upload = bool(getattr(text, "upload", False))
                cancellable = bool(getattr(text, "cancellable", False))
                text = uikit.neutralize_engines(text)
                # _ProgressState deduplicates equivalent message objects and
                # throttles each distinct requester/log card independently.
                await _publish(
                    text, rendered=live_card,
                    markup=cancel_keyboard(cancel_token) if cancellable else None,
                )

            await asyncio.sleep(0.5)
        thread.join()

    await monitor()

    if error[0] and not uploaded_messages.error:
        uploaded_messages.error = error[0]
    if not uploaded_messages and not error[0]:
        error[0] = "No file was downloaded or uploaded."
        uploaded_messages.error = error[0]

    # ── Final status updates ──

    async def _finish(note: str, *, percent: float = 100, upload: bool = True) -> None:
        """Write the final state once to each distinct transfer card.

        The final state is the same Downloading/Uploading card with a result
        note, so no separate status layout appears.
        """
        if progress_state.shared:
            # The batch callback publishes its aggregate final card after all
            # workers finish.  Per-episode completion must not overwrite a
            # different episode's live transfer progress.
            return
        card = _transfer_progress(
            name_override or "Anime episode", percent, None, None, None,
            upload=upload, note=note,
        )
        await _publish(card, force=True, rendered=True)

    if progress_state.targets():
        if uploaded_messages:
            unit = 'episode(s)' if is_playlist else 'file(s)'
            suffix = ""
            if error[0]:
                suffix = f" · ⚠️ some errors, {len(uploaded_messages)} {unit} saved"
            await _finish(f"✅ {len(uploaded_messages)} {unit} uploaded{suffix}")
        elif cancelled[0]:
            await _finish("❌ Cancelled", percent=0, upload=False)
        elif error[0]:
            await _finish(f"❌ {error[0]}", percent=0, upload=False)
        else:
            await _finish("❌ No files were uploaded.", percent=0, upload=False)

    return uploaded_messages, status_msg
