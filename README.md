# AnimeDL ULTRA 📺⬇️⚡

**The ultra all-in-one Telegram bot: advanced anime downloader + universal file leecher, in a single process.**

AnimeDL merges a full anime search & download engine (search, multi-quality episodes, batch downloads, airing scheduler) with a powerful leech engine that can pull files from dozens of sources — direct links, MediaFire, PixelDrain, Gofile, Terabox, Mega, Streamtape, catbox, galleries, torrents/magnets, YouTube & 1000+ yt-dlp sites — and upload them straight to Telegram or mirror them to Google Drive.

---

## ✨ Features

### 🎬 Anime downloader — 8 sources
| Source | Type | Notes |
|---|---|---|
| ⚡ **Hianime** (hianime.at) | built-in | sub + dub, subs extracted; Cloudflare bypass via curl-impersonate TLS (ani-cli v5 port) |
| 🌌 **AllAnime** (api.allanime.day) | built-in | sub + dub, wixmp/fast4speed links, AES-CTR payload decoding (ani-cli v4 port) |
| 🍉 **GogoAnime** | built-in | AES-extractor for encrypt-ajax streams (animdl port); domain via `GOGO_BASE` |
| 🐾 **AnimePahe** (animepahe.si) | built-in | Kwik embed + JS packer unpacker (otaku-watcher port) |
| 🌐 **Animetsu** | built-in | original core |
| 📺 **AniWatch** (aniwatchtv.to) | built-in | original core |
| 🛰️ **Consumet / Aniwatch-API** | optional | self-hosted REST APIs — one-line env config, containers in compose profile |

### 📖 Manga chapter engine — 35 sources (vendored full bot)
Powered by a complete vendored chapter-update engine (`mangarepo/`, MIT — see NOTICE):
`/search <name>` sweeps all 35 sources in parallel (Asura · Comick · Batoto · WeebCentral · MangaPark + more),
users pick a source → series → chapters, and new chapters auto-post as **PDF/CBZ** with per-user
watermarks, promo banners, thumbnails and custom captions. Track via `/list` `/check` `/stop` `/info`,
configure via `/msettings` (quality · interval · watermark · promos · channel link). Owner tools:
`/dbstats` `/banned` `/deluser` `/usersettings`. Channel auto-post listener included.

Switch sources in `/manage` → **Switch source**. Search results are tagged with
their source; episode downloads flow through the same N_m3u8DL-RE + upload
pipeline with per-provider referers.

- **Search & download** — send an anime name or an episode URL, pick quality, get the file
- **▶️ Stream-link mode** — resolve any episode to a direct m3u8 and watch in VLC/MX Player instantly, no download
- **📺 `/anime` info cards** — AniList-powered poster + score + genres, with one-tap "search & download"
- **⏰ `/nextep` countdown** — when does the next episode air? (sub + dub, animeschedule.net — ani-cli port)
- **🕘 `/history` continue-watching** — one-tap "download next episode" from your watch history
- **Multi-quality** — 360p / 720p / 1080p via `N_m3u8DL-RE` + ffmpeg
- **Batch & season downloads** — grab a whole range of episodes in one tap
- **Airing tracker** — auto-downloads new ongoing episodes on an IST schedule
- **MongoDB-backed** — users, admins, bans, force-sub, favorites, channel mapping

### 📥 Leech engine
- **Upload to Telegram** — video / audio / document / photo, auto-split at 2 GB
- **Mirror to Google Drive** — optional, token-based
- **Auto-rename templates** — `{season} {episode} {quality} {audio} {title}` placeholders
- **Thumbnails, zip/unzip with passwords, prefix/suffix, captions styles**
- **Auto-screenshots** after upload, watermark support
- **RSS auto-download** — add a feed, get new items automatically
- **yt-dlp cookies** support (upload `cookies.txt` to the bot)
- **Torrents & magnets** via libtorrent/aria2 with tracker auto-refresh
- **Queue, per-task progress bars, cancel, speed caps**

### 🛡️ Reliability: keep-alive + watchdog
- **Keep-alive** — self-pings `/health` so PaaS dynos (Heroku/Render/Koyeb) never sleep; optional external rendezvous URL (`KEEP_ALIVE_URL`); ping stats surfaced in `/health`
- **Watchdog** (every minute, each alert throttled 15 min):
  - 🐌 **Stall detection** — cancels leech tasks with no progress for `WATCHDOG_STALL_MIN` minutes
  - 🧠 **Memory guard** — gc + scratch cleanup on soft pressure; auto-restart on hard pressure
  - 💽 **Disk guard** — cleans old download scratch, refuses new tasks under critical pressure
  - 📡 **Connection guard** — alerts on Telegram disconnects, restarts if stuck offline
  - ⏰ **Scheduled restart** — `/setrestart 03:30` for a daily hygiene restart (owner)
  - 💓 **Heartbeat file** — JSON liveness marker (`heartbeat.json`) for external supervisors
- **Process watchdog** — `run.sh` restarts on crashes with growing backoff, gives up after `MAX_RESTARTS`, resets after 10 stable minutes
- ❇️ **`/health` command** — rich reliability dashboard: memory/disk bars, watchdog counters, keep-alive stats, leech state

### ⚡ Framework
- **WZGram 3.1.7+** — high-performance Pyrogram fork with the native
  `warpcrypto` MTProto core, newer Telegram layers and sqlite sessions
- FloodWait-aware dispatcher (`FLOOD_SLEEP_THRESHOLD`), tunable worker pool
- Upgrade-integrity guard + automatic repair on boot (Docker/Render/VPS)

### 🧩 One bot, one process
Both cores share a single Telegram session. Command menus, callbacks and
message routing are de-conflicted so `/start`, search, leech and settings all
live together cleanly.

### 🎨 Rich modern UI (Bot API 10.3)
Powered by [richgram](https://github.com/Badmunda05/richgram):
- **Native rich messages** — headings, key/value tables, expandable `<details>`
  sections and brand footers render natively in updated clients
- **Styled buttons** — primary / success / danger / link styles on menus
- **Live progress panels** — Unicode progress bar + speed/ETA/size table +
  system stats, updated in place during every task
- **Automatic fallback** — any client or path that can't render rich gets a
  clean classic-HTML version of the same panel

---

## ⚡ Framework: WZGram

The whole bot runs on **[WZGram](https://github.com/rjriajul/wzgram)** — a
high-performance Pyrogram fork (v3.1.7+):

| | |
|---|---|
| **Crypto core** | `warpcrypto` — MTProto AES/IGE in optimized native code instead of pure-Python `tgcrypto` |
| **API coverage** | Newer Telegram layers, sqlite session storage, extra Bot API helpers (rich messages, widgets) |
| **Cleanup** | Faster dispatcher, no legacy `MIN_CHANNEL_ID` patch needed, modern Python (3.10 – 3.15) |
| **Compatibility** | Installs as the `pyrogram` module name, so every import in this repo is unchanged |

Upgrading from Kurigram/Pyrogram:

```bash
pip uninstall -y kurigram pyrogram wzgram
pip install --force-reinstall --no-cache-dir 'wzgram>=3.1.7'
```

> **Heads-up:** never install Kurigram/Pyrogram *next to* WZGram. An old install
> leaves a `pyrogram/utils/` **package** that shadows WZGram's `utils.py`, and
> every `@Client.on_*` decorator then fails with
> `AttributeError: module 'pyrogram.utils' has no attribute 'unbound_handler_args'`.
> `run.sh` and the Dockerfile now detect and repair that automatically, and
> `shared.py` refuses to boot with an actionable message instead of a mystery
> traceback.

WZGram-specific wiring in this repo:
- `shared.py` — single client, framework detection, upgrade-integrity guard,
  `FLOOD_SLEEP_THRESHOLD` auto-sleep for short FloodWaits
- `CLIENT_WORKERS` / `MAX_CONCURRENT_TRANSMISSIONS` — tuning knobs in `config.py`
- Console → **System → Framework** card shows the live fork + version
- `/about` and the rich About panel report the running framework

## 🖥️ AnimeDL Console (web dashboard)

A first-class operations console ships with the bot — no build step, no
framework, no CDN. It is served by the same process on `$PORT` at `/` (and on
`WEB_PORT` at `/` for local work), so on Render it is simply
`https://<your-app>.onrender.com/`.

| | |
|---|---|
| **Live overview** | Active transfer with ring gauge, speed / ETA / size, KPI cards with sparklines, ring-gauge vitals |
| **Queue** | Pending tasks, the running item, files delivered this session, one-click cancel / clear |
| **Activity** | Event stream fed by task lifecycle, uploads, watchdog actions and a `WARNING+` log bridge |
| **First paint** | Skeleton rows while the first snapshot is in flight — never a blank console on a cold start |
| **System** | CPU / RAM / disk gauges, full keep-alive and watchdog telemetry, runtime + throughput tables |
| **Sources** | Live probe of every anime provider (latency, circuit-breaker state) and engine availability |
| **Commands** | Searchable reference of every Telegram command, click to copy |
| **Logs** | Colour-coded tail of `logs/leechbot.log` with level filters |
| **Settings** | Theme (auto/dark/light), 5 accent presets, live-update toggle, bot settings snapshot |

Quality-of-life: `⌘K`/`Ctrl K` command palette, `/` to search, `R` to refresh,
deep links (`#/system`), auto light/dark, mobile + tablet layouts, and
`?token=…` login that remembers the token.

```text
GET  /                     console (public/index.html)
GET  /api/v1/status        aggregated state (task, queue, system, sources …)
GET  /api/v1/logs?n=200    newest-first parsed log tail
POST /api/v1/cancel        cancel the running task
POST /api/v1/queue/clear   drop queued tasks
POST /api/v1/sources/probe probe every anime provider with a real search
GET  /ws                   WebSocket stream of the same state (~3s)
```

Set `WEB_TOKEN` to require `Authorization: Bearer <token>` (or one-time
`?token=`); leave it empty to keep the console open. `WEB_URL` (or Render's
`RENDER_EXTERNAL_URL`) adds a **📊 Web console** button to `/start`.

Preview the UI locally with demo data — no Telegram credentials needed:

```bash
python3 scripts/preview_console.py --port 8099   # → http://localhost:8099
```

### Console static assets

The bundle is served under `/assets/` **and** at bare `/styles.css`, `/app.js`,
so the console renders correctly behind a reverse proxy that rewrites the base
path. A missing asset used to fail silently as an unstyled page.

## 🛟 Failure behaviour

Bad input and upstream breakage are handled deliberately, not by hope:

| Situation | What the user sees |
|---|---|
| A handler raises | The global error handler logs a deduplicated traceback to the console feed and **clears the button spinner** with a short retry message — previously the tap spun forever and nothing was logged. |
| Support / channel links unset | Buttons are simply omitted (and a `t.me` fallback is used when `BOT_USERNAME` is known) instead of Telegram rejecting the whole card. |
| A search finds nothing | A retry button that replays the query, plus a shortcut to source settings. |
| A card is too long | Clamped at a line boundary with tags re-balanced and a "truncated" marker. |
| Short FloodWait | Slept through transparently (`FLOOD_SLEEP_THRESHOLD`). |
| A typo'd env var (`API_ID=abc`) | Named in the startup banner and clamped to a safe default — previously this aborted the import with a bare `ValueError` that pointed at no particular setting. Out-of-range values (0-second watchdog interval, 0 workers) are bounded. |
| No `LOG_CHANNEL` configured | The user's own status card now shows live progress and resolves to a final result. It was previously only edited inside `if progress_chat_id`, so on a stock install it sat on "preparing…" through an entirely successful download. |
| A task crashes mid-way | The bot releases itself and answers new requests immediately. Previously `SendLogs()` was the only thing that cleared the busy flags, so any exception left `started=True` forever and every later request got "I'm Already Working" until a restart. |
| An upload fails | The task is marked **"finished with errors"** with a count of files that never arrived, the status card names the reason in plain language, and the bytes are not added to the transfer totals. Previously the failure was swallowed: the summary said "TASK COMPLETE" and reported success for a file the user never received. |
| Disk nearly full | The download is refused **before** it starts with the free space in the message, instead of dying mid-transfer with `ENOSPC`. Both the anime and leech paths are covered. |
| Watchdog cleanup during a download | Old scratch files are left untouched while a leech task is starting, running, or finishing. Age alone no longer makes an active download disposable; stale cleanup resumes when the task is idle. |
| Slow upstream source | Circuit-broken and benched so it is not hammered every cycle. |
| A link sent while the bot is busy | It is **queued** and starts by itself the moment the current task ends, keeping the mode that was active when it was sent. Previously it was silently dropped and answered with "I'm Already Working". |
| `/cancel` with nothing running | If links are waiting, it clears the queue and says how many it dropped, instead of "No Active Task To Cancel". |
| A queued task's predecessor finishes | The bot stays marked **busy** until the queued task really ends, so `/cancel` and the live indicators keep working on it. |
| The queue drains | `/queue` and the console's queue card return to **idle** on their own. `Queue.current` used to be set and never cleared, so a finished task kept being reported as "1 running now". |
| A queued task cannot be announced | It goes back to the **front** of the queue rather than vanishing, and is no longer reported as both running and pending. |
| `/drupload` is given a relative path | Every file is found. The leech path built `glob()` results and then joined them onto the same root again, doubling the prefix; `exists()` was then False for every file, video conversion was silently skipped, and the unzip handler produced an empty result while reporting nothing. |
| An unzip source has no files | It is logged instead of silently doing nothing and handing an empty set to the upload step. |
| A download produces a 0-byte file | It is treated as a **failure**, not an episode. Some N_m3u8DL-RE builds exit 0 after a merge their internal ffmpeg failed, leaving an empty `.mkv` — which used to be returned, uploaded, and counted as delivered, while the recoverable `.ts` segments beside it were ignored. The segment-recovery path now runs instead, and the uploader refuses empty or unreadable files outright with a reason. |
| You tap a search result | It opens. Long provider ids (`animetsu:<slug>-2024-season-2`) pushed `anime_<id>` past Telegram's 64-byte `callback_data` limit, and the code truncated it mid-id — so the tap looked up an anime that does not exist and failed with "no episodes found". Results are now addressed by index. |
| A search result title has `<` or `&` | It renders. Titles went into an HTML caption unescaped, so Telegram rejected the whole message for some sources. |
| You tap a stale pagination/episode button | You get "this button is no longer valid" instead of the generic error toast. Callback payloads were parsed with a bare `int(...)`, which raised inside the handler. |
| The AniList metadata card | It reads "Airing", not `RELEASING`; genres carry their emoji and are never duplicated (`Shounen` no longer appears beside `Action`); genres with no emoji are kept instead of silently dropped; and an airing show shows **Ongoing** instead of the string `None` for its episode count. |
| A premium expiry gets corrupted | The user is **not** premium. A malformed `premium_until` fell through the `except ValueError: pass` straight to `return True`, so one bad write granted premium permanently. An unreadable expiry is now treated as expired and logged. |
| AniList is down behind Cloudflare | The download continues without metadata. An outage returns a 503 with an HTML body, and `await resp.json()` ran before the status check — so the `ValueError` escaped the retry that exists for exactly that outage. Non-JSON bodies now degrade to an empty body, and 503/504 joined the retriable set. |
| AniList is slow or rate-limiting | It gives up after a bounded number of retries and the download continues without metadata. The retry used to recurse on itself forever, holding the download task and the queue behind it. |
| The console's connection readout | It reports the transport actually carrying the updates — "reconnecting (polling)" when the socket is down. The footer used to say "websocket" purely because live mode was toggled on, while 5s HTTP polling was doing all the work. |
| A card is too long for Telegram | It is truncated *and still fits*. The clamp used to cut at the limit and then append closing tags plus a "truncated" marker on top, so the result was consistently over the limit — and Telegram rejects an over-long message outright, so the safety net was the thing that failed. |
| A photo caption is edited | It stays under 1024 characters. `reply()`/`edit()` applied the 4096 text limit to captions too, and the system panel re-captioned photos without clamping — Telegram then rejected the edit, so the Refresh button silently did nothing. |
| You pick a video quality | That quality is used. The picker wrote `BOT.Setting.ytdl_format`, which did not exist as a field, while the downloader resolved `BOT.Options.ytdl_format` — never assigned by anything — so **every** yt-dlp download silently used "best" regardless of the choice, and the picker displayed the raw format expression instead of the active preset. |
| You follow a command's own help text | It works. `/rss_add` was documented as `<url> <chat_id>`; the second argument is the download *command*, so following it stored `-100123…` as a mode, which was silently coerced to plain leech — the feed existed and never did what was asked. Bad commands and non-http URLs are now rejected with the valid choices listed. |
| The Animetsu API changes its timestamp unit | Auto-download keeps working. Freshness was `time.time()*1000 - aired_at <= 2h` with the unit assumed to be milliseconds: seconds would read as ancient (nothing is ever fresh, auto-downloads stop silently) and an ISO string raised `TypeError` and killed the whole batch. The window now normalises seconds, milliseconds and ISO text, and an unparseable timestamp falls back to the newest few items instead of dropping them. |
| A schedule lookup fails upstream | The donghua episode is skipped for that cycle and **retried**, not blacklisted. `fetch_schedule_list()` returned `[]` both for "nothing airs today" and for "the request failed", and the watcher stores that set and calls `db.mark_processed()` when a Chinese show is not in it — so one outage permanently marked every donghua episode as done. A failed fetch now returns `None`, and an unknown schedule skips the cycle without marking anything. |
| `/nextep` on a show that is airing today | It shows the countdown. The countdown timestamp is scraped from HTML; when it arrived without a UTC offset the subtraction raised `TypeError`, the per-show `except` swallowed it at DEBUG level, and the bot then reported "no scheduled episodes" for a show with an episode that day. |
| You type a range like `1-9999` | You are told the show has 12 episodes instead of the bot walking thousands of nonexistent ones. The only check was `start > end`; a stop at the last real episode is now applied and absurd ranges are refused. |
| A feed or alias cannot be saved | You are told it was **not** saved and why, instead of "✅ RSS feed added". Both files are now written atomically (`tmp` + `fsync` + `replace`), so a crash mid-write cannot truncate the existing one. |
| You pick a 480p download | You get 480p, and it is tried in the right order. The quality ranking table existed twice, as `{"360":1,"720":2,"1080":3,"auto":4}`, and 480 — a resolution most providers offer — was in neither. It therefore sorted to `99`, i.e. **after** 1080p, and no quality keyboard offered it at all. Both keyboards now use one shared ranker. |
| You start a settings prompt then change your mind | The next command (or any of the command list) disarms the prompt. Previously the flag stayed armed forever and your next plain message — an anime search, a link title — was swallowed as the answer, e.g. "Invalid number. Please try again." for the auto-delete delay. |

## 🧪 Quality gate

Every change is checked by four suites plus a static-analysis gate. All of it
runs without Telegram credentials or a live MongoDB.

```bash
# 1. static analysis — the crash-class set must stay empty
ruff check --select E9,F63,F7,F82,F821,F823,B006,B008,B904,B012 .

# 2. unit/behaviour suites
python3 tests/test_manga.py         # manga engine
python3 tests/test_admin.py         # admin surface
python3 tests/test_v4202.py         # download pipeline invariants
python3 tests/test_ux_guards.py     # UX regressions (see below)

# 3. console smoke test (headless)
python3 scripts/preview_console.py --port 8099 &
npm i jsdom && node tests/web/console_smoke.js 8099
```

**`tests/test_ux_guards.py`** fences off the bug classes that shipped before
and were invisible in logs:

| Guard | What it catches |
|---|---|
| **Dead buttons** | A button whose `callback_data` no handler routes — taps did nothing at all. Understands `filters.regex` handlers, the leech catch-all whitelist, and string-compare dispatchers. |
| **Unbound locals** | Augmented assignment on a module global without a `global` declaration → `UnboundLocalError` swallowed by `try/except`, feature silently dead. |
| **Empty URL buttons** | A `url=` button built from an optional config value. Telegram rejects the **entire message** with `Button_url_invalid`, so an unset `SUPPORT_CONTACT` used to make the cancel/done/welcome cards fail to send at all. |
| **Silent no-ops** | Every `uikit` delivery helper must return a result — `richgram` logs-and-returns-`None` on a bad target, which looks like success. |
| **Oversized cards** | Text over Telegram's 4096-char limit is rejected outright; long tracebacks must be clamped with balanced tags. |
| **Unbounded state** | Per-user session dicts must be LRU-capped with a TTL or they leak for the life of the process. |
| **Missing indexes** | Ban / force-sub / favourites / continue-watching lookups are per-message hot paths; the index plan must cover them. |
| **Dead UI** | Anything user-visible must have a writer *and* a reader. The download queue had both `/queue` and a whole console panel but no `Queue.add()` and no `Queue.next()` anywhere, so it could only ever render "empty" and queued links vanished. The guard requires a caller for both and proves a queued item actually runs. |
| **Stuck-or-idle races** | A task that hands over to the next one must not be marked idle by its predecessor's `finally`, and must be cancellable while it runs. |
| **Path building** | A path returned by `glob()` already includes the pattern root; re-joining it onto that root silently doubles the prefix for relative roots. The guard asserts the hazard is real, then rejects the pattern anywhere in the tree. |
| **Failed lookups are not answers** | A helper must not return its "empty" value for "I could not fetch it". The guard drives the real watcher: an unreachable schedule must mark **nothing** as processed (while a genuinely empty schedule still does), and a gate like premium must fail closed on data it cannot parse, never open. |
| **Upstream degradation** | A response whose *body* is not what the status code implies must not raise through the caller: parse failures degrade to an empty body, and scraped timestamps are normalised to aware UTC before any arithmetic. The guard feeds a real HTML 503 to AniList and an offset-less timestamp to the schedule scraper. |
| **Active downloads are not scratch** | The watchdog must not delete files solely because their mtime is old. Its guard drives the real cleanup function with a running task, a current queue item, and an idle control: active files survive, while stale files are still removed after the task ends. |
| **Quality ordering** | No module may re-declare its own priority dict; ordering goes through `cantarella.core.utils.sort_qualities()` (low→high, `auto` last, `720`/`720p` deduped, unknown labels kept but placed after known ones). Every quality keyboard must offer 480p, and the episode-range parser must clamp to the real episode count and reject nonsense. |
| **Callback payloads** | No `callback_data` may exceed 64 bytes, no payload may be *truncated* (silent corruption), no handler may parse one with a bare `int(...)`, and search results must be addressed by index rather than by a source-supplied id that can be arbitrarily long. |
| **Phantom state** | Every `BOT.Setting` / `Options` / `Mode` / `State` attribute read anywhere in the module must be declared on the class. A missing declaration is a silent fork: one writer creates it, another reader looks somewhere else, and the feature does nothing. |
| **Help-menu drift** | `/help` must not advertise a command that no handler routes (`/madeup`), must not hide a command that does work (`/alias`, `/tosho`, `/setwm`), and must not contain tappable-looking non-commands. It also pins `/rss_add`'s real syntax. |

**`tests/web/console_smoke.js`** boots `index.html` + `app.js` in jsdom, walks
all eight views, and fails on any JS error, a blank view, a skeleton that never
clears, or an unpopulated Framework card.

## 📋 Commands (highlights)

| Command | What it does |
| :--- | :--- |
| `/start` · `/help` | Welcome + full help menu |
| *(send anime name)* | Search anime |
| *(send anime/episode URL)* | Open episode / series download |
| `/ongoing` · `/schedule` | Today's airing schedule |
| `/anime <name>` | AniList info card → search & download |
| `/nextep <name>` | Next episode countdown (sub/dub) |
| `/history` | Continue watching — one-tap next episode |
| `/nyaasearch <q>` | Search Nyaa torrents → one-tap leech (season packs) |
| `/tosho <q>` | AnimeTosho DDL search → one-tap leech (no torrents needed) |
| `/manage` | Anime bot settings (admin) |
| `/autodel` | Auto-delete timer for posted files (admin) |
| `t.me-link` · MediaFire · PixelDrain · Gofile · Terabox · Mega · … | Send any supported link → leech menu |
| `/tupload <link>` | Leech a link to Telegram |
| `/ytupload <url>` | Download via yt-dlp |
| `/glupload <url>` | Download an image gallery |
| `/settings` | Leech settings panel |
| `/queue` · `/status` · `/cancel` · `/cancel_all` | Queue control |
| `/sysstats` | CPU / RAM / disk / network |
| `/autorename` · `/setname` · `/format` · `/speed` | Naming & quality options |
| `/rss_add` … | RSS auto-download |
| `/stats` · `/users` · `/admins` · `/broadcast` | Anime-bot admin tools |
| `/ping` · `/restart` · `/logs` · `/update` | Maintenance |

<details>
<summary><b>All BotFather commands (copy-paste)</b></summary>

```text
start - Start the bot
help - Help and features
favorites - View favourite anime (Admin)
ongoing - Today's anime schedule
autodel - Set auto-delete timer (Admin)
manage - Anime bot settings (Admin)
stats - Anime bot statistics (Admin)
maplist - View anime mappings (Admin)
setmap - Set anime mapping (Admin)
unmap - Remove anime mapping (Admin)
admins - View bot administrators (Admin)
users - View total users (Admin)
tupload - Leech a link to Telegram
gdupload - Mirror to Google Drive
drupload - Upload a local directory
ytupload - Download with yt-dlp
glupload - Download image galleries
formats - List formats for a URL
preview - Preview a gallery (dry run)
settings - Leech settings menu
setname - Set custom filename
autorename - Auto-rename template
alias - Create command alias
aliases - List command aliases
unalias - Remove command alias
format - Set yt-dlp quality
speed - Set bandwidth limit
queue - View download queue
cancel - Cancel current leech task
cancel_all - Cancel & clear queue
sysstats - System statistics
status - Active leech task + queue
screenshot - Screenshot tool
rss_add - Add RSS auto-download feed
rss_list - List RSS feeds
rss_remove - Remove RSS feed
rss_check - Check RSS feeds now
ping - Check bot latency
restart - Restart the bot (Admin)
broadcast - Broadcast a message (Admin)
```
</details>

---

## ⚙️ Configuration

Copy `.env.example` → `.env` and fill in:

| Variable | Required | Description |
| :--- | :---: | :--- |
| `API_ID` / `API_HASH` | ✅ | From [my.telegram.org](https://my.telegram.org) |
| `BOT_TOKEN` | ✅ | From [@BotFather](https://t.me/BotFather) |
| `OWNER_ID` | ✅ | Your numeric Telegram user ID |
| `MONGO_URL` | ✅ | MongoDB connection string |
| `DUMP_ID` | ➖ | Chat for leech uploads (falls back to request chat) |
| `SUPPORT_CONTACT` | ➖ | Support link shown in the UI |
| `TARGET_CHAT_ID` / `MAIN_CHANNEL` / `LOG_CHANNEL` | ➖ | Anime posting channels |
| `FORMAT` / `CAPTION` | ➖ | Filename & caption templates |
| `ALLOWED_USERS` | ➖ | Extra leech users (default: owner only) |
| `GOGO_BASE` | ➖ | GogoAnime domain override (rotates often) |
| `KEEP_ALIVE_*` | ➖ | Self-ping keep-alive (interval, external URL, on/off) |
| `WATCHDOG_*` | ➖ | Stall/memory/disk/connection watchdog thresholds |
| `MAX_RESTARTS` | ➖ | Process-level crash restart limit (run.sh watchdog) |
| `ANIMEDL_CONSUMET_URL` | ➖ | Self-hosted Consumet API → adds the source |
| `ANIMEDL_ANIWATCH_URL` | ➖ | Self-hosted Aniwatch API → adds the source |
| `DEFAULT_UPLOAD_MODE` | ➖ | `media` or `document` |

All variables are documented inline in `.env.example`.

---

## 🚀 Deployment

### Docker (recommended)
```bash
cp .env.example .env    # edit values
docker compose up -d
```

### VPS / Linux
```bash
sudo apt install -y python3-pip ffmpeg aria2 p7zip-full unrar-free unzip
pip install -r requirements.txt   # installs WZGram (Telegram framework)
bash run.sh
```

Once running:
- `GET /` on `$PORT` — **AnimeDL Console** (live dashboard, see below)
- `GET /api/v1/status` — the JSON that powers it
- `GET /health` on port **8080** — health/uptime JSON
- `GET /` on port **8081** — the same console, standalone (for local debugging)

### Heroku
Deploy as-is — `Procfile`, `Aptfile` and `runtime.txt` are included.

### Windows
```bash
pip install -r requirements.txt
python scripts/fetch_binary.py   # fetch N_m3u8DL-RE.exe
python main.py
```

---

## ⚠️ Disclaimer

This project is for **educational purposes** only. You are responsible for
complying with the laws and platform terms of your jurisdiction and for the
content you download and distribute. The authors assume no liability for
misuse.

---

## 📄 License & attribution

- Anime downloader core: **GPL-3.0** — see [`LICENSE`](LICENSE)
- Leech engine: based on LeechBot, released under the **MIT License** —
  see [`LICENSES/LeechBot-LICENSE`](LICENSES/LeechBot-LICENSE)
- [`N_m3u8DL-RE`](https://github.com/nilaoda/N_m3u8DL-RE) binary is bundled
  for convenience; all rights remain with its authors.

See [`NOTICE.md`](NOTICE.md) for details.
