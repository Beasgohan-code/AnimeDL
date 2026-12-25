from wzgram import Client, filters
from wzgram.enums import ButtonStyle, ParseMode
from wzgram.types import InlineKeyboardMarkup, Message
from animedl.button import Button as InlineKeyboardButton
import asyncio
import logging
from datetime import datetime

from animedl.core.database import db
from animedl.core.state import user_watch_next, user_search_results
from animedl.core.images import get_random_image
from animedl.core.utils import decode_data, encode_data
from config import OWNER_ID
import uikit
from richgram import rich_thinking
import config
from animedl.telegram.decorators import check_ban, check_fsub

logger = logging.getLogger(__name__)


from anime_sources import SOURCE_CYCLE, SOURCE_NAMES
import os as _os


def _source_cycle() -> list:
    """Sources available in the /manage cycle; remote ones appear when configured."""
    cycle = list(SOURCE_CYCLE)
    if _os.getenv("ANIMEDL_CONSUMET_URL"):
        cycle.append("consumet")
    if _os.getenv("ANIMEDL_ANIWATCH_URL"):
        cycle.append("aniwatchapi")
    return cycle


def _next_source(current: str) -> str:
    cycle = _source_cycle()
    if current not in cycle:
        return cycle[0]
    return cycle[(cycle.index(current) + 1) % len(cycle)]


def _source_name(source_id: str) -> str:
    return SOURCE_NAMES.get(source_id, source_id.upper())


async def check_admin(filter, client, message):
    try:
        user_id = message.from_user.id
        if user_id == OWNER_ID:
            return True
        return await db.is_admin(user_id)
    except Exception as e:
        logger.error(f"Exception in check_admin: {e}")
        return False

admin = filters.create(check_admin)

@Client.on_message(filters.private & filters.command("manage") & admin)
@check_ban
@check_fsub
async def handle_settings(client: Client, message):
    # Unified settings (merged repo): same menu as /settings
    from leechbot.utility.helper import send_settings
    await send_settings(client, message, message.id, True)

@Client.on_message(filters.private & filters.command("autodel") & admin)
@check_ban
@check_fsub
async def handle_autodel(client: Client, message):
    args = message.command
    if len(args) < 2:
        current_val = await db.get_user_setting(0, "autodel_time", 0)
        status = f"{current_val} seconds" if current_val > 0 else "disabled"
        return await uikit.reply(message, uikit.panel(
            "🕒 Global Auto-Delete",
            uikit.kv([("Current", uikit.code(status))]),
            uikit.kv([("Usage", uikit.code("/autodel 600"))]),
            uikit.note("600 seconds is 10 minutes. Send /autodel 0 to turn it off."),
            level=3), client=client)

    try:
        seconds = int(args[1])
    except ValueError:
        return await uikit.reply(message, uikit.panel(
            "⚠️ Invalid Value",
            uikit.note("Send a number of seconds, for example <code>/autodel 600</code>."),
            level=3), client=client)
    if seconds < 0:
        return await uikit.reply(message, uikit.panel(
            "⚠️ Invalid Value", uikit.note("Enter a positive number of seconds."),
            level=3), client=client)

    await db.set_user_setting(0, "autodel_time", seconds)

    if seconds > 0:
        mins = seconds // 60
        await uikit.reply(message, uikit.panel(
            "✅ Auto-Delete Set",
            uikit.kv([("Delay", uikit.code(f"{seconds} seconds (about {mins} min)"))]),
            uikit.note("Files sent to users will be deleted after this time."),
            level=3), client=client)
    else:
        await uikit.reply(message, uikit.panel(
            "✅ Auto-Delete Disabled",
            uikit.note("Files sent to users will stay in the chat."),
            level=3), client=client)

@Client.on_message(filters.command(["ongoing", "schedule"]))
@check_ban
@check_fsub
async def handle_ongoing_schedule(client: Client, message):
    from animedl.telegram.ongoing import fetch_schedule_list

    status_msg = await uikit.reply(
        message,
        uikit.panel(
            "📆 Fetching today's schedule",
            uikit.note("Fetching the latest anime release schedule...")
            + rich_thinking(),
            level=3,
        ),
        client=client,
    )
    if status_msg is None:
        return
    user_id = message.from_user.id
    active_source = await db.get_user_setting(user_id, "active_source", None)
    if not active_source:
        active_source = await db.get_user_setting(0, "active_source", "hianime") or "hianime"
    if active_source == "all":
        active_source = "hianime"
    schedule = await asyncio.to_thread(fetch_schedule_list, source=active_source)

    if not schedule:
        await uikit.edit(
            status_msg,
            uikit.panel(
                "📆 Schedule unavailable",
                uikit.note("No anime schedule was found for today, or the source could not be reached."),
                level=3,
            ),
            client=client,
        )
        return

    date_str = datetime.now().strftime("%d %b %Y")
    rows = []
    for item in schedule:
        title = uikit.esc(item.get("title") or "Unknown title")
        time = uikit.esc(item.get("time") or "?")
        rows.append((title, f"🕒 {time} HRS"))
        # Keep the card bounded even when a source returns a huge schedule.
        if len(uikit.kv(rows)) > 2800:
            rows.pop()
            break
    panel = uikit.panel(
        "📆 Today's anime releases",
        uikit.note(f"<b>{uikit.esc(date_str)}</b> · {uikit.esc(active_source)}"),
        uikit.kv(rows),
        level=3,
    )
    await uikit.edit(status_msg, panel, client=client)

async def _handle_app_download(client, message, token: str):
    """DM handoff from the Mini App: `/start dl_<token>` queues one episode.

    The token is single-use and bound to the Telegram user who requested it.
    Adult titles are re-checked here, because the permission can change after
    the link was made.  The episode then goes through the same quality flow as
    the bot's own buttons.
    """
    from animedl.webapp import handoff
    from animedl.webapp.routes import _adult_allowed
    from animedl.scraper import catalog
    from animedl.core.state import user_episodes
    from animedl.telegram.plugins.callbacks.media import media_flow_supported, start_media_flow
    from animedl.telegram.plugins.callbacks.download import start_episode_download

    user_id = message.from_user.id
    request = handoff.redeem(token, user_id)
    if request is None:
        return await uikit.send(client, message.chat.id, uikit.panel(
            "⌛ Link expired",
            uikit.note("This download link has expired or was already used. "
                       "Open the app and tap Download again."),
            level=3,
        ))

    series_id, index = request["series_id"], request["episode_index"]
    adult_ok = await _adult_allowed()
    try:
        info = await catalog.series(series_id, allow_adult=adult_ok)
    except Exception:
        info = None
    if not info or (info.get("adult") and not adult_ok):
        return await uikit.send(client, message.chat.id, uikit.panel(
            "⚠️ Not available",
            uikit.note("This title is not available right now."),
            level=3,
        ))
    # Count episodes exactly as the app does (every listed row, in order), so
    # the index the user tapped is the episode that gets queued.
    episodes = [dict(row) for row in (info.get("episodes") or [])]
    ep_url = (episodes[index].get("url") if 0 <= index < len(episodes) else None)
    if not ep_url:
        return await uikit.send(client, message.chat.id, uikit.panel(
            "⚠️ Episode not found",
            uikit.note("That episode is no longer listed for this title."),
            level=3,
        ))
    user_episodes[user_id] = {
        "title": info.get("title") or "Anime",
        "anime_title": info.get("title"),
        "episodes": episodes,
        "url": series_id,
        "cover": info.get("cover") or "",
        "adult": bool(info.get("adult")),
        "page": index // 20,
    }
    if media_flow_supported(ep_url, None):
        # The source reports real qualities, audio and subtitles: let the user pick.
        return await start_media_flow(client, message, index, ep_url)
    # No quality choices from this source: download its best stream straight away.
    # The download edits a status card. The user's /start message cannot be edited
    # by the bot, so the card is a new message the bot sends in the DM.
    anchor = await uikit.send(client, message.chat.id, uikit.panel(
        "📥 Preparing download", uikit.note("One moment…"), level=3))
    if anchor is None:
        return None
    await start_episode_download(client, _DMDownloadRequest(message.from_user, anchor), "auto", index)


class _DMDownloadRequest:
    """The small part of a callback query that the download path reads. ``message``
    is the bot's own status card. There is no button to answer, so answer() does nothing."""

    def __init__(self, from_user, message):
        self.from_user = from_user
        self.message = message
        self.data = ""

    async def answer(self, *_args, **_kwargs):
        return None


async def _fallback_card(client, message):
    """Error card for /start and /help: same look as the other command cards."""
    await uikit.send(client, message.chat.id, uikit.panel(
        "⚠️ Something went wrong",
        uikit.note("Please try again in a moment. If it keeps happening, tell the bot owner."),
        level=3,
    ))


@Client.on_message(filters.private & filters.command("start"))
@check_ban
@check_fsub
async def handle_start(client: Client, message):
    # Mini App hand-off: /start dl_<token> (see animedl/webapp/handoff.py).
    if len(message.command) > 1 and str(message.command[1]).startswith("dl_"):
        return await _handle_app_download(client, message, str(message.command[1])[3:])
    # Handle deep-link file retrieval (no fsub needed for file links from channel)
    if len(message.command) > 1:
        data = message.command[1]
        try:
            decoded = decode_data(data)
            # Format: msgid_chatid OR startId-endId_chatid
            if "_" in decoded:
                msg_id_part, chat_id = decoded.split("_")
                status_msg = await uikit.send(client, message.chat.id, uikit.panel(
                    "📥 Fetching your files", uikit.note("Please wait a moment…"), level=3))

                try:
                    # Handle Auto-Delete if enabled (Global Setting)
                    autodel_time = await db.get_user_setting(0, "autodel_time", 0)
                    notify_msg = None

                    if "-" in msg_id_part:
                        start_id, end_id = map(int, msg_id_part.split("-"))
                        for m_id in range(start_id, end_id + 1):
                            try:
                                copy_msg = await client.copy_message(
                                    chat_id=message.chat.id,
                                    from_chat_id=int(chat_id),
                                    message_id=m_id
                                )
                                if autodel_time > 0:
                                    from animedl.telegram.download import schedule_deletion
                                    asyncio.create_task(schedule_deletion(client, message.chat.id, copy_msg.id, autodel_time))
                                await asyncio.sleep(0.3)
                            except Exception:
                                pass # skip if message deleted or not found
                    else:
                        copy_msg = await client.copy_message(
                            chat_id=message.chat.id,
                            from_chat_id=int(chat_id),
                            message_id=int(msg_id_part)
                        )
                        if autodel_time > 0:
                            from animedl.telegram.download import schedule_deletion
                            asyncio.create_task(schedule_deletion(client, message.chat.id, copy_msg.id, autodel_time))

                    if autodel_time > 0:
                        mins = autodel_time // 60
                        notify_msg = await uikit.send(client, message.chat.id, uikit.panel(
                            "🗑 Files will be deleted",
                            uikit.kv([("After", uikit.code(f"{mins} min ({autodel_time} s)"))]),
                            uikit.note("Save them to your Saved Messages if you want to keep them."),
                            level=3,
                        ))
                        from animedl.telegram.download import schedule_deletion
                        asyncio.create_task(schedule_deletion(client, message.chat.id, notify_msg.id, autodel_time))

                    await status_msg.delete()
                    return
                except Exception as e:
                    logger.error(f"deep-link file fetch failed: {e}")
                    await uikit.edit(status_msg, uikit.panel(
                        "❌ Could not fetch the files",
                        uikit.note("Something went wrong. Please try again later."),
                        level=3), client=client)
                    return
        except Exception:
            pass

    # Record user
    await db.add_user(message.from_user.id)

    from animedl.telegram.rich_cards import start_card, start_keyboard, show_card

    is_admin = await db.is_admin(message.from_user.id)
    # Public web console link (only when the deployment exposes one)
    _web = (_os.getenv("WEB_URL") or _os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if _web and not _web.startswith(("http://", "https://")):
        _web = "https://" + _web
    markup = start_keyboard(message.from_user.id, is_admin=is_admin, console_url=_web)

    try:
        await show_card(client, message, start_card(message.from_user), markup)
    except Exception as e:
        logger.error(f"Error in start_command: {e}")
        await _fallback_card(client, message)

@Client.on_message(filters.private & filters.command("favorites") & admin)
@check_ban
@check_fsub
async def handle_favorites(client: Client, message):
    user_id = message.from_user.id
    favorites = await db.get_favorites(user_id)

    if not favorites:
        return await uikit.reply(
            message,
            uikit.panel(
                "❤️ Favorite anime",
                uikit.note("Your favorites list is empty. Search for an anime to add it."),
                level=3,
            ),
            client=client,
        )

    from animedl.scraper import catalog
    favorite_results = []
    for fav in favorites:
        favorite_results.append({
            "id": fav["id"], "title": fav.get("title") or fav["id"],
            "source": fav.get("source") or fav.get("site") or "Favorites",
            "url": fav.get("url") or "", "cover": fav.get("cover") or "",
            "type": "ANIME", "catalog": bool(fav.get("catalog")),
            "adult": bool(fav.get("adult") or catalog.is_adult_id(str(fav["id"]))),
        })
    user_search_results[user_id] = favorite_results
    from animedl.core.state import user_search_queries, user_search_pages
    user_search_queries[user_id] = "Favorites"
    user_search_pages[user_id] = 0

    from animedl.telegram.rich_cards import result_keyboard, search_card, show_card
    await show_card(
        client, message,
        search_card("Favorites", favorite_results, notice="❤️ Your saved anime"),
        result_keyboard(favorite_results, query="Favorites", notice="❤️ Your saved anime"),
    )

@Client.on_message(filters.private & filters.command("help"))
@check_ban
@check_fsub
async def handle_help(client: Client, message):
    await db.add_user(message.from_user.id)
    from animedl import ui
    from animedl.telegram.rich_cards import help_keyboard, help_pages, show_card

    pages = help_pages(message.from_user)
    markup = help_keyboard(0, len(pages))
    try:
        await show_card(client, message, pages[0], markup)
    except Exception as e:
        logger.error(f"Error in help command: {e}")
        await _fallback_card(client, message)

# ─────────────────────────────────────────────
#  /health — full reliability dashboard
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("health") & admin)
async def handle_health_cmd(client: Client, message):
    import reliability

    kd = reliability.watchdog.stats()
    ka = reliability.keepalive.stats()
    from leechbot.utility.helper import getTime
    from leechbot.utility.variables import BOT, Queue, BotStats
    from datetime import datetime as _dt

    uptime = getTime(int((_dt.now() - BotStats.start_time).total_seconds()))
    mem_pct = min(100, int(kd["mem_rss_mb"] / max(1, config.WATCHDOG_MEM_HARD_MB) * 100))
    disk_pct = 100
    try:
        import shutil as _sh
        du = _sh.disk_usage(str(config.WORK_PATH))
        disk_pct = int(du.used / du.total * 100)
    except Exception:
        pass

    body = (
        uikit.heading("❇️ Health", level=3)
        + uikit.kv([
            ("🟢 Status", uikit.code("healthy" if not kd["disk_pressure"] and kd["mem_action"] != "hard" else "degraded")),
            ("⏱️ Uptime", uikit.code(uptime)),
            ("🧠 Memory", uikit.code(f"{uikit.bar(mem_pct, 12)} {kd['mem_rss_mb']} MB")),
            ("💽 Disk", uikit.code(
                f"{uikit.bar(disk_pct, 12)} {disk_pct}% · "
                f"{kd['disk_free_mb']} MB free" if kd["disk_free_mb"] else "?")),
            ("💓 Heartbeat", uikit.code(f"{kd['heartbeat_age_s']}s ago" if kd["heartbeat_age_s"] is not None else "n/a")),
        ])
        + uikit.details("🐕 Watchdog", uikit.kv([
            ("Checks", uikit.code(kd["checks"])),
            ("Task idle", uikit.code(f"{kd['task_idle_s']}s")),
            ("Stall cancels", uikit.code(kd["stall_actions"])),
            ("Restarts", uikit.code(kd["restarts"])),
            ("Auto-restart", uikit.code("on" if config.WATCHDOG_AUTO_RESTART else "off")),
        ]))
        + uikit.details("💓 Keep-alive", uikit.kv([
            ("Pings", uikit.code(f"{ka['total_pings']} ({ka['failed_pings']} failed)")),
            ("Interval", uikit.code(f"{ka['interval']}s")),
            ("Last OK", uikit.code(f"{ka['last_ok_ago_s']}s ago" if ka["last_ok_ago_s"] is not None else "pending")),
            ("Last error", uikit.code(str(ka.get("last_error") or "none")[:80])),
        ]))
        + uikit.details("📥 Leech", uikit.kv([
            ("Task active", uikit.code("yes" if getattr(BOT.State, "task_going", False) else "no")),
            ("Queue", uikit.code(Queue.size() if hasattr(Queue, "size") else 0)),
        ]))
        + uikit.footer("reliability")
    )
    panel = uikit.panel("Health", body, level=3, with_footer=False)
    await uikit.reply(message, panel, client=client)


# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
#  /diag — full download-pipeline self-test, live on this server
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("diag") & admin)
async def handle_diag(client: Client, message):
    """Runs a REAL mini pipeline: search 'dr stone' on hianime → episode 1 →
    resolve → check an m3u8 comes back. Reports the EXACT stage that fails
    on THIS server (search / episode list / resolve / stream host)."""
    import traceback
    from anime_sources import search_provider
    from anime_sources.base import cached_streams
    steps = []

    def mark(ok, name, detail=""):
        steps.append(("✅" if ok else "❌", name, detail))

    status = await uikit.reply(message, uikit.panel(
        "🔬 Download Pipeline Diagnostic",
        uikit.note("Running a full test of the download pipeline. This takes up to 30 seconds."),
        level=3), client=client)

    # stage 1: search
    results = []
    try:
        results = search_provider("hianime", "dr stone") or []
        mark(bool(results), "Search (hianime 'dr stone')", f"{len(results)} results")
    except Exception as e:
        mark(False, "Search (hianime 'dr stone')", f"{type(e).__name__}: {str(e)[:60]}")

    anime_id, ep_url = None, None
    if results:
        # stage 2: episode list
        try:
            anime_id = results[0]["id"].split(":", 1)[-1]
            from anime_sources import list_provider_episodes
            eps = list_provider_episodes("hianime", anime_id) or []
            mark(bool(eps), "Episode list", f"{len(eps)} episodes for {anime_id}")
            if eps:
                ep_url = eps[0]["url"]
        except Exception as e:
            mark(False, "Episode list", f"{type(e).__name__}: {str(e)[:60]}")

    # stage 3: resolve (servers page → embed → stream host)
    resolved = None
    if ep_url:
        try:
            from anime_sources import get_provider, provider_id_for_url
            prov = get_provider(provider_id_for_url(ep_url))
            resolved = cached_streams(f"res:diag:{ep_url}", prov.resolve, ep_url)
            ok = bool(getattr(resolved, "streams", []))
            mark(ok, "Resolve (embed → stream URLs)",
                 f"{len(resolved.streams)} streams" if ok else "no streams")
        except Exception as e:
            mark(False, "Resolve (embed → stream URLs)", f"{type(e).__name__}: {str(e)[:60]}")

    # stage 4: downloader binary
    try:
        from anime_sources.streamdl import _find_binary
        b = _find_binary()
        import os as _os
        mark(True, "Downloader binary", f"{_os.path.basename(b)} (exec ✓)")
    except Exception as e:
        mark(False, "Downloader binary", str(e)[:60])

    # stage 5: key service (megacloud)
    try:
        from anime_sources.megacloud import _decryption_key
        k = _decryption_key()
        mark(bool(k), "MegaCloud key service", f"key {k[:6]}…" if k else "all key repos unreachable")
    except Exception as e:
        mark(False, "MegaCloud key service", str(e)[:60])

    all_ok = all(s == "✅" for s, _, _ in steps)
    rows = [(f"{s} {n}", uikit.code(d) if d else "—") for s, n, d in steps]
    verdict = (uikit.note("🟢 Everything works. Downloads should succeed.") if all_ok
               else uikit.note("🔴 Fix the failing step above. Send this report to support."))
    panel = uikit.panel(
        f"🔬 Download Pipeline Diagnostic · v{config.VERSION}",
        uikit.kv(rows),
        verdict,
        level=3,
    )
    try:
        await uikit.edit(status, panel, client=client)
    except Exception:
        await uikit.reply(message, panel, client=client)


#  /sources — live probe of every anime source
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("source_health") & admin)
async def handle_sources(client: Client, message):
    """Search-probe every provider IN PARALLEL from THIS server and show
    which sources are actually alive right now — the only ground truth
    that matters, since blocks are per-IP/per-region."""
    import concurrent.futures as _cf
    import html as _html
    from anime_sources import search_provider
    from anime_sources.base import SOURCE_CYCLE, SOURCE_NAMES
    from anime_sources.hianime import BASES as HIANIME_BASES

    order = [s for s in SOURCE_CYCLE if s not in ("animetsu", "aniwatch")]

    def _probe(src):
        # Bypass search_provider()'s swallow-all wrapper: a Cloudflare 403
        # and a genuine empty result must NOT look the same — report the
        # concrete block reason so a dead source can actually be fixed.
        from anime_sources.base import get_provider, describe_source_error
        try:
            res = get_provider(src).search("dr stone")
            return src, (f"✅ {len(res)} results" if res else "⚠️ 0 results")
        except Exception as e:
            return src, f"❌ {describe_source_error(e)}"

    status = await uikit.reply(message, uikit.panel(
        "🩺 Source Health",
        uikit.note("Probing every source in parallel from this server. This takes up to 15 seconds."),
        level=3), client=client)
    with _cf.ThreadPoolExecutor(max_workers=len(order)) as pool:
        futs = {pool.submit(_probe, s): s for s in order}
        verdicts = {}
        for f in _cf.as_completed(futs):
            try:
                src, verdict = f.result()
                verdicts[src] = verdict
            except Exception as e:
                verdicts[futs[f]] = f"❌ probe crash: {type(e).__name__}"

    # Verdicts carry raw error text from the sites: escape them as cell values.
    rows = [(_html.escape(SOURCE_NAMES.get(s, s), quote=False),
             _html.escape(verdicts[s], quote=False))
            for s in order if s in verdicts]
    hints = uikit.kv([
        ("ANIMEDL_HIANIME_BASE", uikit.code("https://hianime.bz")),
        ("GOGO_BASE", uikit.code("…")),
        ("ANIMEDL_ANIWAVE_BASE", uikit.code("…")),
        ("ANIMEDL_ANIMEGG_BASE", uikit.code("…")),
        ("ANIMEDL_AWI_BASE", uikit.code("…")),
    ])
    panel = uikit.panel(
        "🩺 Source Health",
        uikit.note("Live from this server."),
        uikit.kv(rows),
        uikit.heading("Fix a dead source", level=4),
        uikit.note("Set these on the host (for example Render environment variables):"),
        hints,
        uikit.note(f"HiAnime mirrors tried: {len(HIANIME_BASES)}"),
        level=3,
    )
    try:
        await uikit.edit(status, panel, client=client)
    except Exception:
        await uikit.reply(message, panel, client=client)


#  /setrestart — schedule the daily hygiene restart
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("setrestart") & admin)
async def handle_setrestart(client: Client, message):
    if message.from_user.id != OWNER_ID:
        return await message.reply(
            "<blockquote>❌ ᴏᴡɴᴇʀ ᴏɴʟʏ ᴄᴏᴍᴍᴀɴᴅ.</blockquote>", parse_mode=ParseMode.HTML
        )

    import reliability as _rel
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        current = await _rel._get_scheduled_restart()
        current_str = f"{current[0]:02d}:{current[1]:02d}" if current else "off"
        return await message.reply(
            "<blockquote>⏰ <b>Usage:</b> <code>/setrestart HH:MM</code> (24h) or <code>/setrestart off</code>\n"
            f"📅 <b>Current:</b> <code>{current_str}</code>\n\n"
            "Bot restarts daily at that time to keep memory clean.</blockquote>",
            parse_mode=ParseMode.HTML,
        )

    raw = args[1].strip()
    try:
        parsed = _rel.parse_restart_time(raw)
    except ValueError as e:
        import html as _html
        return await uikit.reply(message, uikit.panel(
            "⏰ Invalid Time",
            uikit.note(_html.escape(str(e), quote=False)),
            uikit.note("Use 24-hour time, for example <code>/setrestart 04:30</code>, "
                       "or <code>/setrestart off</code>."),
            level=3), client=client)

    await _rel.set_scheduled_restart(raw if parsed else None)
    if parsed:
        await message.reply(
            f"<blockquote>✅ <b>Daily auto-restart scheduled at</b> <code>{parsed[0]:02d}:{parsed[1]:02d}</code>. "
            "The watchdog will handle it.</blockquote>",
            parse_mode=ParseMode.HTML,
        )
    else:
        await message.reply(
            "<blockquote>✅ <b>Daily auto-restart disabled.</b></blockquote>",
            parse_mode=ParseMode.HTML,
        )


# ─────────────────────────────────────────────
#  /anime — AniList info card (poster, score, genres)
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("anime"))
async def handle_anime_info(client: Client, message):
    from animedl.core.state import user_ani_search
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await uikit.reply(message, uikit.panel(
            "📺 Anime Info",
            uikit.kv([("Usage", uikit.code("/anime solo leveling"))]),
            uikit.note("Get info about any anime, then tap to download."),
            level=3,
        ), client=client)
    name = parts[1].strip()

    sts = await uikit.reply(message, uikit.panel(
        "🔍 Fetching anime info", uikit.note("Looking up AniList…"), level=3), client=client)
    ani = None
    try:
        from animedl.core.anilist import TextEditor
        ani = TextEditor(name)
        await ani.load_anilist()
        adata = ani.adata or {}
    except Exception as e:
        logger.error(f"anime info error: {e}")
        adata = {}

    if not adata:
        return await uikit.edit(sts, uikit.panel(
            "📺 Anime Info",
            uikit.note("No anime found for that name. Try the romaji or English title."),
            level=3), client=client)

    title = (adata.get("title") or {}).get("romaji") or (adata.get("title") or {}).get("english") or name
    score = adata.get("averageScore")
    episodes = adata.get("episodes") or "Ongoing"
    # adata arrives normalised ("Airing"), so this must not re-title it — and
    # the episode field is null for airing shows, which used to print as "None".
    from animedl.core.anilist import normalize_status
    status = normalize_status(adata.get("status"))
    import re as _re
    description = _re.sub(r"<[^>]+>", "", adata.get("description") or "").strip()
    if len(description) > 400:
        description = description[:400] + "…"
    genres = ", ".join((adata.get("genres") or [])[:5]) or "N/A"
    season = adata.get("season")
    season_year = adata.get("seasonYear")
    season_str = f"{str(season).title()} {season_year}" if season or season_year else "N/A"
    score_str = f"{score}/100" if score is not None else "N/A"

    # Every AniList value is user-visible text: escape it before it reaches HTML.
    esc = uikit.esc
    body = uikit.kv([
        ("⭐ Score", uikit.code(score_str)),
        ("📼 Episodes", uikit.code(episodes)),
        ("📡 Status", uikit.code(status)),
        ("🗓 Season", uikit.code(season_str)),
        ("🎭 Genres", uikit.code(genres)),
    ])
    if description:
        body += uikit.note(f"<i>{esc(description)}</i>")
    caption = uikit.panel(f"◆ {esc(title)} ◆", body,
                          uikit.note("Tap below to search download links"), level=3)
    # Photo captions are limited to 1024 characters.
    caption = uikit.clamp_html(caption, 1024)

    user_ani_search[message.from_user.id] = name
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔍 Search & download", callback_data="aisearch")],
        [InlineKeyboardButton("❌ Close", callback_data="adl_close")],
    ])
    poster = None
    try:
        poster = await ani.get_poster()
    except Exception:
        pass
    try:
        await sts.delete()
    except Exception:
        pass
    try:
        if poster:
            await client.send_photo(message.chat.id, poster, caption=caption,
                                    reply_markup=keyboard, parse_mode=ParseMode.HTML)
        else:
            await client.send_message(message.chat.id, caption,
                                      reply_markup=keyboard, parse_mode=ParseMode.HTML)
    except Exception:
        await client.send_message(message.chat.id, caption,
                                  reply_markup=keyboard, parse_mode=ParseMode.HTML)


# ─────────────────────────────────────────────
#  /nextep — next-episode countdown (ani-cli port)
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("nextep"))
async def handle_nextep(client: Client, message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await uikit.reply(message, uikit.panel(
            "⏰ Next Episode",
            uikit.kv([("Usage", uikit.code("/nextep one piece"))]),
            uikit.note("Shows when the next episode airs."),
            level=3,
        ), client=client)
    query = parts[1].strip()

    sts = await uikit.reply(message, uikit.note("⏰ Checking the airing schedule…"), client=client)
    import asyncio as _asyncio
    from animedl.core import airschedule
    try:
        entries = await _asyncio.to_thread(airschedule.lookup, query)
    except Exception as e:
        return await uikit.edit(sts, uikit.error_panel(
            "Schedule lookup failed", e,
            hint="Try the romaji title (e.g. <code>/nextep Sousou no Frieren</code>) "
                 "or retry in a minute — the schedule service may be busy."),
            client=client)

    if not entries:
        return await uikit.edit(sts, uikit.panel(
            "⏰ Airing Schedule", uikit.note("No matches found for that title."), level=3))

    body = ""
    for it in entries:
        rows = [
            ("🇯🇵 Title", uikit.code(it["jpn"])),
            ("📡 Status", uikit.code(it["status"])),
        ]
        if it.get("next_sub_ep"):
            rows.append(("🎧 Next Sub", uikit.code(f"EP {it['next_sub_ep']} in {it.get('sub_countdown') or '?'}")))
        if it.get("next_dub_ep"):
            rows.append(("🔊 Next Dub", uikit.code(f"EP {it['next_dub_ep']} in {it.get('dub_countdown') or '?'}")))
        if not it.get("next_sub_ep") and not it.get("next_dub_ep"):
            rows.append(("ℹ️", uikit.code("no scheduled episodes")))
        body += uikit.heading(f"📺 {uikit.esc(it['title'])}", level=4) + uikit.kv(rows)
    panel = uikit.panel("⏰ Next Episode", body, level=3)
    await uikit.edit(sts, panel, client=client)


# ─────────────────────────────────────────────
#  /history — continue watching
# ─────────────────────────────────────────────
@Client.on_message(filters.private & filters.command("history"))
async def handle_history(client: Client, message):
    user_id = message.from_user.id
    items = await db.get_history(user_id)
    if not items:
        return await uikit.reply(message, uikit.panel(
            "🕘 Watch History",
            uikit.note("📭 No watch history yet. Download an episode and it will show up "
                       "here with a one-tap “next episode” button."),
            level=3,
        ), client=client)

    user_watch_next[user_id] = [it.get("next") or "" for it in items]
    rows = []
    for i, it in enumerate(items):
        label = it.get("title") or "Anime"
        ep = it.get("ep") or "?"
        rows.append([InlineKeyboardButton(
            f"⏭ {label[:28]} — EP {ep} ➜ {int(ep) + 1 if ep.isdigit() else 'next'}",
            callback_data=f"wnext_{i}",
        )])
    rows.append([InlineKeyboardButton("🗑 Clear history", callback_data="wclear")])

    await uikit.reply(message, uikit.panel(
        "🕘 Continue Watching",
        uikit.note("Tap an entry to download its next episode."),
        level=3,
    ), client=client, reply_markup=InlineKeyboardMarkup(rows))
