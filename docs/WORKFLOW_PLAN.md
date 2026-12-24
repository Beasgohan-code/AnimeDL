# Interactive search → download workflow: audit and plan

Status: **Phase 1 (audit) and Phase 2 (plan) complete. Phase 3 not started.**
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
