# AnimeDL 📺⚡

Anime-only Telegram source catalog and downloader, with the existing leech and
operations dashboard retained. **No manhua, manga, or manhwa sources are included.**

## Anime catalog

- **148 individual scraper modules** in `animedl/scraper/sites/site_*.py`.
- Four additional non-duplicate upstream video adapters.
- AllAnime and AnimePahe built-ins, plus legacy alias entries, for **161
  catalog entries** total (152 registered site entries + provider/legacy keys).
- **107 sources enabled** and **54 disabled** after a live audit of every
  registered source. Disabled sources remain in the registry for diagnostics
  but are skipped by search, series, and stream resolution until a future probe
  proves them alive again.
- **Round 2 additions** (each with its own dedicated scraper module):
  - New keys: `anichin` (Anichin), `animekhor` (AnimeKhor), `anime4i` (Anime4i),
    `donghuafun` (DonghuaFun), `hianime_io` (HiAnime.io), `animeflv_at`
    (AnimeFLV.at), and `hentaipulse` (HentaiPulse.com, adult).
  - Upgraded legacy placeholders into full dedicated modules with real source
    extraction: `hgasm` (HentaiGasm), `hbros` (HentaiBros), `hcity`
    (HentaiCity), and `hmama` (HentaiMama) — all marked adult.
  - Re-enabled `anipm` after its domain moved to `anipm.pk`, replacing the
    retired generic adapter with a JSON-API module (search, series, playback
    bootstrap/session stream resolution).
- **14 new dedicated scrapers** added in round 1:
  - SFW: `animekaizoku` (AnimeKaizoku), `anikotocz` (Anikoto.cz),
    `monoschinos` (MonosChinos), `animeav1` (AnimeAV1), `tioanime` (TioAnime),
    `animesdigital` (AnimesDigital), `animexin` (AnimeXin), and
    `donghuastream` (DonghuaStream).
  - Adult (`adult=True`): `hentaisea`, `hstreamtv` (HentaiStream.tv),
    `hmoon` (Hentai-Moon), `hhd` (HentaiHD), `hanimetv` (HentaiAnime.tv), and
    `hvideotv` (HentaiVideo.tv).
- Search, series/episode lookup, stream extraction, and downloads share
  `animedl/scraper/catalog.py`.
- The current adult total is **45** entries, all marked 18+. The admin
  `/adult on` / `/adult off` switch is the global master control; regular users
  also need Premium and an explicit `/usettings` opt-in.
- Each source has an independent module and registry entry. A dedicated module
  contains its own search/series/sources parsing; the shared helpers only
  provide HTTP, HTML, and stream extraction utilities. Source health and
  failures are isolated so one unavailable site does not break the others.

The source registry is loaded by `animedl/scraper/site_registry.py`; the
upstream video adapters are in `animedl/scraper/upstream/`.

### Engine and UI improvements

- **Bounded HTTP retries/backoff** for transient 429/5xx and network failures
  in the shared scraper client, with capped `Retry-After` handling.
- **Concurrent search** with a shared deadline, 56 lanes, 4 s per-source
  timeouts, a 150-result diverse cap (at least two results per contributing
  source), and failure isolation so slow or dead sources never block results.
- **Smarter ranking/dedupe** normalizes titles for duplicate detection and
  prefers richer metadata (poster, year, rating, genres, description) when
  relevance is tied.
- **Stream quality/fallback** unescapes HTML entities, folds near-duplicate
  query variants, drops ad/chat/recaptcha hosts, and orders direct HLS/MP4
  streams by quality before embeds.
- **TTL caching** for search (120 s), series (600 s), episode sources (600 s),
  and source lists (300 s), plus a series cache in the site engine.
- **Stream ranking** deduplicates URLs, drops known ad hosts, and prefers
  direct/HLS playable streams with the best quality first.
- **Richer result metadata** (poster/cover, year, rating, status, episode
  count, genres, description) is preserved by the catalog and web API.
- **Source health/status UI**: enabled/disabled counts, disabled reasons,
  health filters, source picker in anime search, loading skeletons, retry
  states, richer result cards, and mobile/theme polish across the console and
  Telegram Mini App.

### Live audit notes

The audit probed every registered source over public HTTP/API endpoints only
(no credentials, paywalls, or login bypass). Sources whose domains are parked,
expired, TLS-broken, behind a Cloudflare challenge, timed out consistently, or
repurposed were disabled with a reason in `animedl/scraper/anime_sites.py`
(`DEAD_SOURCES`). A few live sites remain intermittent or return no results for
some queries (for example donghua-only catalogs queried with a Japanese title,
or anti-bot pages that rate-limit); they remain enabled and isolated. Adult
sites are listed but gated by the existing global and per-user 18+ controls.

## Download and UI stack

- **Wzgram** is the direct Telegram client (`wzgram` imports).
- **Richgram** is vendored in `richgram/` and provides rich headings, tables,
  styled buttons, premium emoji, and classic-HTML fallback.
- **Aria2c** handles segmented direct downloads with eight connections.
- **yt-dlp** handles HLS/DASH and embed pages; **FFmpeg** handles HLS remuxing
  and MP4/MKV output. `/engines` reports what is installed.
- Existing single-episode, quality, range, batch, favorites, and upload
  workflows remain connected to the catalog downloader.

### Custom Telegram emoji

To use your own IDs, set `PREMIUM_EMOJI_FILE` to a JSON object mapping Unicode emoji to numeric
Telegram custom emoji IDs belonging to your bot, for example
`{"🔍": "123456789", "✅": "123456790"}`. Relative paths are resolved from
the project root; `assets/emoji.custom.json` is also detected automatically.
Premium emoji are always on. Without a custom file, the bundled
`assets/emoji.json` IDs are used; any ID Telegram rejects falls back to the
standard Unicode emoji.

### Anime media delivery

`/usettings` → **Media preferences** controls Video versus Document delivery,
MP4/MKV output, and Auto/Custom/Off pictures. MP4 media uses Telegram video
upload; MKV and other containers remain documents unless a successful remux
produces MP4. Auto pictures use a real video frame or the provider cover, never
the repository's static `thumb.jpg`. Conversion and artwork failures fall back
to the original download without losing the episode.

## Setup

```bash
python3 -m pip install -r requirements.txt
# Install system tools for the selected engines:
#   apt install ffmpeg aria2
cp .env.example .env
# Set API_ID, API_HASH, BOT_TOKEN, OWNER_ID and MONGO_URL in .env
python3 main.py
# Or use the watchdog launcher:
./run.sh
```

Docker builds install `ffmpeg` and `aria2` from `Dockerfile`.

## Docker and Render

### Test the container locally

```bash
docker build -t animedl .
docker run --rm --env-file .env -p 8080:8080 animedl
# In another terminal:
curl -f http://127.0.0.1:8080/live
curl -f http://127.0.0.1:8080/health
```

The container listens on `0.0.0.0:${PORT:-8080}`. Set `KEEP_ALIVE_PORT` to
override that port, or `KEEP_ALIVE_HOST` to change the bind address.

### Deploy with the included Render blueprint

1. Push the repository to GitHub and open **Render → New → Blueprint**.
2. Connect the repository; Render reads the root `render.yaml` and builds the
   included `Dockerfile`.
3. Fill the required `API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`, and
   `MONGO_URL` values when Render prompts. Set `WEB_TOKEN` to protect the
   console/API; never commit these values.
4. Deploy and check `https://<your-service>.onrender.com/live` and `/health`.
   The logs should show the keep-alive loop and its public `/live` target.

`render.yaml` uses the **free test plan**. Free instances can still spin down;
the public self-ping is best-effort and cannot override Render's limits. Choose
an always-on paid plan for reliable production Telegram polling. Render provides
`RENDER_EXTERNAL_URL`; AnimeDL converts it to `/live`, waits 25 seconds before
the first keep-alive cycle, and then pings every 300 seconds by default. The existing
`KEEP_ALIVE_URL` full-URL override and `KEEP_ALIVE_ENABLED` switch are still
supported. See `.env.example` for all tuning options.

### Telegram session reliability

The shared client keeps its existing `animedl_session` session in
`SESSIONS_PATH` (default `/tmp/animedl/sessions`). The Docker Compose setup
mounts a named volume at `/tmp/animedl`; on Render or another PaaS, configure a
persistent disk/volume for that directory if you want the authorization to
survive instance replacement. Do not delete the session file during a restart.
The initial MTProto handshake is bounded by `TELEGRAM_START_ATTEMPTS` (default
`5`), after which the process supervisor can retry with backoff.

Wzgram may report a large `time offset` when the host clock is wrong. AnimeDL
cannot change the container host's clock; synchronize it with NTP. Repeated
handshake timeouts together with a growing offset usually indicate a host
clock/network problem rather than a bad bot token.

The health/self-ping pattern is adapted from
[Beasgohan-code/Fiona](https://github.com/Beasgohan-code/Fiona) (Nyxa). Only
that deployment pattern is used here; Fiona's music bot is not included.

### Optional standalone keep-alive runner

`main.py` already starts AnimeDL's in-process keep-alive loop. The top-level
`keep_alive.py` is an optional **separate ping process** for setups that want a
sidecar; it does not bind a port, start another web server, or start Telegram.
It is not started automatically by AnimeDL.

```bash
# Check the configured target once (useful for a deployment check):
KEEP_ALIVE_PING_URL=https://your-app.example.com/live python3 keep_alive.py --once

# Run continuously:
python3 keep_alive.py
```

With no explicit ping URL, Render's `RENDER_EXTERNAL_URL` is converted to
`/live`; without a public URL it pings local `/health` using `PORT` or
`KEEP_ALIVE_PORT`. Set `KEEP_ALIVE_ENABLED=false` or
`KEEP_ALIVE_SELF_PING=false` to disable the standalone runner. Do not run it
alongside `main.py` unless duplicate pings are intentional; the normal Render
setup only needs the existing in-process loop.

## Useful commands

| Command | Purpose |
|---|---|
| `/search <title>` | Search the selected catalog source, or all sources |
| `/sources` | Richgram source browser and 18+ control (admin) |
| `/adult on` / `/adult off` | Enable or disable adult sources globally (admin) |
| `/engines` | Check Aria2c, yt-dlp, FFmpeg, and legacy engine availability |
| `/source_health` | Probe the legacy providers (admin) |
| `/usettings` | Premium status and per-user 18+ preference |
| `/favorites` | Open saved anime series |
| `/manage` | Existing bot settings |

Sending an anime title or a supported series/episode URL also works. Catalog
series and episode routes use private `catalog://` URLs so they cannot be
confused with public source links.

## Validation

```bash
python3 -m compileall -q animedl anime_sources leechbot main.py shared.py
```

The catalog can be inspected without Telegram credentials:

```bash
python3 -c "from animedl.scraper import catalog; print(len(catalog.source_rows()))"
```

`ALLOW_ADULT` defaults to `false` when no persisted owner setting exists. Run
the existing standalone regression scripts directly:

```bash
for test in tests/test_admin.py tests/test_v4202.py tests/test_ux_guards.py tests/test_e2e_binary.py; do
  python3 "$test"
done
```

A full `pytest` or `unittest` discovery run still requires removing the legacy
tests' module-level `sys.exit()` calls; the standalone suites avoid that legacy
collection issue.

Live source availability depends on the upstream sites and the deployment IP;
registry count is not a guarantee that every site is reachable.

## Attribution and licenses

The original **AniwatchTvdl/Cantarella** GPL notices are retained in `LICENSE`.
Anime scraper and UI attribution is recorded in `NOTICE.md`; leech, Richgram,
and other third-party notices remain in `LICENSES/` and `licenses/`.
