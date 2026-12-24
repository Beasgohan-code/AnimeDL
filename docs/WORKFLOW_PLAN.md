# Interactive search → download workflow: audit and plan

Status: **Step 1 implemented, Step 1.5 (reliability) and Step 1.6 (final
integration) checked.** Verification is local (real engine and FFmpeg on
generated media) plus mock/callback tests. Live provider and live Telegram
behaviour is not verified.
Seasons, decrypt/merge stages and persistent job history are not started.
This document records what the code actually supports today, so the
workflow work is built on verified data rather than assumptions.

## 1. Audit findings (verified in code)

### Data model (`anime_sources/base.py`)
| Object | Fields that exist | What is missing |
|---|---|---|
| `SearchResult` | `id`, `title`, `provider`, `type`, `cover`, `url` | no season, part, year, genres, or alternative titles |
| `Episode` | `number`, `url`, `title`, `data_id` | no season or part association |
| `Stream` | `url`, `quality` (string, e.g. `"720"` or `"auto"`), `audio` (`"sub"` or `"dub"`), `headers`, `subtitles` | no audio-language list, no container, no file size |
| `ResolvedEpisode` | `title`, `ep_num`, `season` (default `"1"`), `streams`, `subtitles` (VTT URLs) | `season` is not populated from a provider season list |

- Audio is modelled as **sub vs dub only**. Multiple embedded audio tracks and
  languages such as Hindi, Malayalam or Tamil are not represented anywhere.
- Subtitles exist on `Stream` and `ResolvedEpisode` for only a few providers
  (`kaiwave`, `zangetsu`, and others). They are not shown to the user.

### Quality selection (`animedl/telegram/plugins/callbacks/anime.py`)
- The quality card is **hard-coded**: 360, 480, 720, 1080, auto, all.
- The real resolutions are known only after `resolve()`, which the bot does not
  call before showing the card. The engine chooses the resolution at download
  time (`-sv res='<n>':for=best`), so a missing resolution fails inside the
  engine instead of being hidden in the UI.
- Consequence: the card can offer qualities the episode does not have. It must
  change only after a real resolve step exists.

### Seasons
- `SearchResult` and `Episode` have no season field. Seasons are not discovered
  by any provider interface today.
- Season or part selection therefore cannot be built from current provider
  data. It requires per-provider investigation of the series page first.

### Download and progress (`anime_sources/streamdl.py`, `animedl/telegram/download.py`)
- Real progress comes from the engine's stdout (`parse_progress_line`).
- Cancellation (`animedl/core/cancel.py`) kills the engine child; this works
  for the engine path.
- Stages are not explicit. The engine emits no decrypt or merge events, so
  those stages cannot be shown as real.

### Environment limit
- Outbound network from the sandbox shell is limited to GitHub, npm and PyPI.
  Provider sites could not be queried with `curl` during this audit.
- Live provider responses must therefore be captured through the browsing tool
  or in the user's own deployment. Tests for provider shapes must use recorded
  fixtures, not guessed responses.

## 2. Plan

The full request is several independent features. They are ordered by
dependency and by what can be verified without live provider access.

1. **Media-option resolution (per episode, cached).** Call `resolve()` when the
   user taps an episode. Build a normalised `MediaOptions` object from the
   returned `Stream`s: qualities that actually exist, `sub`/`dub` groups,
   and subtitle tracks. Cache by episode URL with a short TTL. Show only what
   the result contains; if resolve fails, show the error and keep the episode.
2. **Quality / audio / subtitle cards built from `MediaOptions`.** Keep the
   existing `dl_`/`go_` callback family. Put the selected values in a compact
   server-side session keyed by a short token, so callback data stays under 64
   bytes and never contains media URLs.
3. **Season and part support.** Only after a provider is confirmed to expose
   seasons in recorded responses. Providers without seasons keep the flat list.
4. **Explicit stage tracking.** Extend `animedl/core/progress.py` with stage
   transitions reported by the code that performs them (download, upload),
   not inferred from percentages.
5. **Persistent job history for `/downloads`.** Use the existing database
   layer. Store compact job rows (title, episode, stage, status), not provider
   objects.

Explicitly out of scope: DRM circumvention or access-control bypass.

## 3. Open decisions for the owner

- Step 1 adds one network `resolve()` per episode tap, which adds latency and
  can fail. Confirm this trade-off is acceptable.
- Languages beyond sub/dub (Hindi, Malayalam, Tamil and others) cannot be shown
  until a provider reports them. They will not be invented.
- Season support depends on which providers are kept. This ties into the
  dead-site list still awaiting input.

## 4. Step 1 implementation status

Built (verified by tests with mock provider shapes, see
`tests/test_media_selection.py`):

- `anime_sources/media.py`: `normalize()` turns resolved streams and subtitles
  into `MediaOptions`; `resolve_media_options()` uses the same
  `res:<provider>:<url>` cache key as the download, so a tap followed by a
  download makes one provider call.
- `animedl/telegram/media_flow.py`: owner-scoped, expiring selection sessions
  with short tokens; stage logic (quality → audio → subtitles → ready); cards
  and keyboards built only from reported options.
- `animedl/telegram/plugins/callbacks/media.py`: `mq_ ma_ ms_ mc_ mgo_`
  handlers. A failed resolve shows the reason and offers `Auto (best)`.
- `anime_sources/__init__.py` (`download_provider_episode`): optional
  `audio_preference` (no silent substitution) and `subtitle_urls` (chosen
  tracks only). It works on a copy of the cached resolve object.
- `animedltv.py`: `media_choice` plumbing; `media_choice_supported()` gates the
  flow to the provider route.

Not verified:

- No recorded live provider response was available, so which real qualities,
  audio labels and subtitle tracks each provider reports is still unknown.
- Whether the engine actually embeds the chosen subtitle track in the final
  file is not verified end to end.
- Legacy and catalog routes keep the old fixed quality card. Their options are
  not provider-verified; this is a known limitation.
- Telegram rendering of the new cards has not been checked in a live chat.

## 5. Step 1.5: media-selection reliability

Labels: **MOCK** = tested with fake providers or downloader (proves our reaction,
not provider behaviour). **CODE** = verified by reading or running code paths
without a live service. **LIVE** = checked against a real site or Telegram chat
(none done here).

### Verified

| Area | Result | Label |
|---|---|---|
| Single-flight resolve: concurrent taps on one episode make one provider call | Per-key lock in `anime_sources/media.py`; tested with 4 threads | MOCK |
| Different episodes resolve in parallel (no global lock) | Tested with 3 slow fake providers | MOCK |
| Failed resolve is not cached; next caller retries | Tested under concurrency and sequentially | MOCK |
| Cache isolation per episode URL and per provider id | Keys are `res:<provider>:<url>` | MOCK |
| Strict quality: explicit 720p with only 480p offered fails, no fallback download | `download_provider_episode` | MOCK |
| Non-strict legacy path keeps nearest-quality fallback | Unchanged behaviour | MOCK |
| Audio: no matching track fails with a message, never substitutes | Existing tests | MOCK |
| Subtitles: a chosen track missing from the source is an error, not dropped | `download_provider_episode` | MOCK |
| Subtitles: failed embed is announced; no false "embedded" message; file still delivered | Downloader and embed mocked | MOCK |
| "No subtitles" disables embedding (`subtitle_urls=()`) | Existing tests | MOCK |
| Filename carries the real audio label (`DUB`), not hard-coded `JP` | `download_provider_episode` | MOCK |
| Owner-scoped, expiring sessions; unknown tokens answered, not crashed | Existing tests | MOCK |
| Duplicate Start is refused; a started card stays locked; retry is Back → episode (new session) | `media_handlers` fixture | MOCK |
| A stale episode list (new search) refuses Start instead of picking by index | `on_media_start` checks the episode URL | MOCK |
| Ready card has Back to the episode | Keyboard built in `media_flow.py` | CODE |
| Callback registry: every generated `mq_ ma_ ms_ mc_ mgo_ ep_ dl_ dlcancel_ go_ anime_details_ix_ anime_ix_ sl_ adl_cancel` matches a registered handler | Read from pyrogram `func.handlers` and run through each regex filter | CODE |
| Callback data stays under 64 bytes (tokens are 8 hex characters) | Longest generated form is `dlcancel_<8 hex>` at 17 bytes | CODE |
| Legacy episode card: fixed 360/480/720/1080 and "All qualities" removed; Auto and stream-link kept; `dl_<q>_<i>` handlers still registered for old messages | `callbacks/anime.py` | CODE |

### Fixed in this step

- Repeated Start after a finished download could queue a second transfer. Now
  locked; retry is through Back.
- Strict media choices fell back to the nearest quality, and "all qualities"
  could fetch variants of other heights. Strict choices now only retry the same
  height.
- Filename always said `JP`, even for dubs.
- A failed subtitle embed was swallowed and the success message still said
  "ENG". Now the failure is reported.
- The Start path used a stale episode index. Now checked against the episode URL.

### Not verified

- **LIVE:** which qualities, audio labels and subtitle tracks each real provider
  returns. The sandbox has no access to provider sites beyond the reachability
  checks listed earlier.
- **LIVE:** that FFmpeg embeds the subtitle track in the final file.
- **LIVE:** Telegram rendering of the cards and Cancel button.
- Legacy and catalog routes still have no reported quality data. Their options
  are reduced to Auto, not verified.
- The concurrency tests were run against the fixed code only. They were not run
  against the pre-fix code to confirm they fail there.

### Test status

- Full suite: 250 passed, 11 subtests. The three progress-reliability tests
  listed in the previous checkpoint now pass.
- `compileall` and `git diff --check`: clean.
- Test files: `tests/test_media_selection.py` (Step 1, 28 tests) and
  `tests/test_media_reliability.py` (Step 1.5, 10 tests).

## 6. Step 1.6: final integration verification

Labels:
* **REAL-LOCAL** - real downloader engine (bundled N_m3u8DL-RE and the ffmpeg
  fallback, both tried), real FFmpeg embed and real stream probing, against
  media generated for the test and served from 127.0.0.1. No provider is reached.
* **CALLBACKS** - real Telegram callback handlers with fake query objects; the
  upload and transport are replaced. No live Telegram call.
* **MOCK** - fakes for the provider or downloader.
* **LIVE** - a real site or Telegram chat. **None done in this step.**

### Bugs found and fixed

| Bug | Effect for the user | Fix | Proof |
|---|---|---|---|
| Relative download folder (default `anime_downloads`) was passed to the engine child, which runs inside the task folder | Output never found: "Downloader did not produce a file" / file-making errors | `download_stream` makes the task folder absolute | REAL-LOCAL, `test_relative_download_folder_still_produces_the_file` (fails on the old code) |
| Cancel ignored during the engine's ffmpeg fallback (plain `subprocess.run`) | Cancel did not stop a transfer; a 33 s transfer ran to the end | Fallback runs through the cancel-aware runner | REAL-LOCAL, `test_cancel_stops_a_real_transfer_and_leaves_no_file[re]` (3 s to stop instead of 33 s) |
| Every subtitle tagged `language=eng`, `title=English` | A Spanish track was labelled English | Per-track label from the source; language from the label, else `und` (never guessed) | REAL-LOCAL, `test_chosen_spanish_track_is_not_tagged_as_english` |
| Two runs of one episode/quality shared a task folder | Concurrent runs could pick up each other's output | Unique folder per run; removed after success and after failure | MOCK (`test_each_run_gets_its_own_task_directory`) and REAL-LOCAL (two simultaneous downloads) |
| Second Start for the same episode (another card) ran a second copy | Two transfers of one episode at once | Per-episode guard in `start_episode_download`; second Start refused with a message | CALLBACKS, `test_duplicate_start_from_two_sessions_for_one_episode_is_refused` |
| An early refusal left the card locked ("Already started") | No way to retry from that card | Refusal returns False; the card unlocks | CALLBACKS, `test_refused_start_unlocks_the_card_for_retry` |
| Sub choice named `[JP]` | Wrong audio label in the filename | `[SUB]` for an explicit sub choice; legacy route keeps `[JP]` | REAL-LOCAL, `test_sub_choice_downloads_the_sub_stream_and_names_the_file` |
| HiAnime: no ZokoAnime server listed → immediate error | "no ZokoAnime server available" (reported by the user) | MegaPlay fallback runs in that case; error names the servers listed | MOCK, `tests/test_hianime_zoko_fallback.py` (fails on the old code) |

### Verified

| Requirement | Result | Label |
|---|---|---|
| Authorised provider resolution through media selection and download | The real callbacks, `start_episode_download`, the real downloader route and the real engine run against a fake provider. Only the provider's URL check is patched | REAL-LOCAL + CALLBACKS (PROVIDER seam only) |
| Audio selection and correct output filename | dub → `[DUB]`, 3 s stream; sub → `[SUB]`, 2 s stream (probed) | REAL-LOCAL |
| Subtitle selection through FFmpeg embedding and final output | Chosen English track is embedded with title and language; Spanish is not labelled English | REAL-LOCAL |
| No-subtitle behaviour | "No subtitles" embeds nothing | REAL-LOCAL |
| Unavailable selected track | Clear error, no file written | REAL-LOCAL |
| Subtitle fetch failure | Video delivered; user told subtitles were not embedded; no false success | REAL-LOCAL |
| Quality not offered | Refused, no silent substitution | REAL-LOCAL |
| Ready, Back, Start, retry, Cancel, expiry | Callbacks registered; Back is `ep_<n>`; expired session refused; owner-only Cancel; "gone" after finish | CALLBACKS |
| Duplicate Start protection | Same card and across cards; refused start unlocks the card | CALLBACKS |
| Cache expiry, isolation, concurrent single-flight | Expiry refetches; isolation per episode and provider; concurrent taps make one call | MOCK |
| Callback data under 64 bytes | Longest is 17 bytes (`dlcancel_<8 hex>`) | CODE |

### Not verified

- **LIVE:** real provider responses, real CDN behaviour, and whether real
  providers report the audio labels and subtitle formats the tests assume.
- **LIVE:** Telegram delivery, the live Cancel button, and card rendering in a chat.
- **LIVE:** the HiAnime fix against the live site. The fix is verified only
  with a recorded listing shape.
- The legacy `dl_all` route still tries fixed 360/720/1080; it is not offered
  from the new cards.
- The guard does not persist across a bot restart (in-memory, by design for this step).
- Concurrency tests were run against the fixed code. Not every one was run against the old code.

### Test status

- Full suite: 288 passed, 11 subtests (includes 35 Step 1.6 integration tests,
  3 HiAnime tests).
- `compileall` and `git diff --check`: clean.
