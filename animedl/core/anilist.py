import logging
from aiohttp import ClientSession
from asyncio import sleep as asleep
from random import choice
from datetime import datetime
import re

logger = logging.getLogger(__name__)

# AniList lookups are cached by (title, year) and were never evicted; cap it so
# a large library does not grow the process forever.
from animedl.core.state import BoundedDict

ani_cache = BoundedDict(maxsize=1024, ttl=24 * 60 * 60)
# Dummy reporting utility
class Report:
    async def report(self, message, level="info", log=True):
        logger.info(f"[{level.upper()}] {message}")

rep = Report()

# Dummy decorator for logging
def handle_logs(func):
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            logger.warning(f"Error in {func.__name__}: {e}")
            return None
    return wrapper

# Simple parser fallback if guessit is not available
try:
    from guessit import guessit as parse
except ImportError:
    def parse(name):
        # Very basic parsing
        return {"anime_title": name}

CAPTION_FORMAT = """
<blockquote><b>◆ {title} ◆</b></blockquote>
<b>✦━━━━━━━━━━━━━━━━━━━━━━━━✦</b>
<blockquote><i>➥ Sᴇᴀsᴏɴ:- {anime_season}
➥ Eᴘɪsᴏᴅᴇ:- {ep_no}
➥ Sᴛᴀᴛᴜs:- {status}
➥ Gᴇɴʀᴇs:- {genres}
➥ Aᴜᴅɪᴏ:- {audio}</i></blockquote>
<b>✦━━━━━━━━━━━━━━━━━━━━━━━━✦</b>
<b><i>⌬ Pᴏᴡᴇʀᴇᴅ ʙʏ:- AɴɪᴍᴇDʟ</i></b>
"""

GENRES_EMOJI = {
    "Action": "👊", "Adventure": "🪂", "Comedy": "🤣",
    "Drama": "🎭", "Ecchi": "💋", "Fantasy": "🧞",
    "Hentai": "🔞", "Horror": "☠️", "Mahou Shoujo": "☯️", "Mecha": "🤖", "Mystery": "🔮",
    "Psychological": "♟️", "Romance": "💞", "Sci-Fi": "🛸", "Slice of Life": "☘️",
    "Sports": "⚽️", "Supernatural": "🫧", "Thriller": "🥶",
    "Isekai": "🌌", "Historical": "🏯", "Music": "🎶", "Martial Arts": "🥋",
    "School": "🏫", "Military": "🎖️", "Demons": "😈", "Vampire": "🧛‍♂️", "Space": "🚀",
    "Game": "🎮", "Crime": "🚓", "Parody": "😂", "Detective": "🕵️‍♂️", "Tragedy": "💔",
    "Yaoi": "👨‍❤️‍👨", "Yuri": "👩‍❤️‍👩", "Kids": "🧒", "Harem": "👸", "Music & Idol": "🎤",
    "Post-Apocalyptic": "☢️", "Cyberpunk": "💽", "Samurai": "🗡️", "Time Travel": "⏳"
}

GENRE_NORMALIZATION = {
    "Action & Adventure": "Action",
    "Romantic Comedy": "Comedy",
    "Shounen": "Action",
    "Shoujo": "Romance",
    "Seinen": "Drama",
    "Josei": "Drama",
    "Slice-of-Life": "Slice of Life",
    "Magical Girl": "Mahou Shoujo",
    "Science Fiction": "Sci-Fi",
    "Psychological Thriller": "Psychological",
    "Suspense": "Thriller",
    "Martial-Arts": "Martial Arts",
    "Fantasy Adventure": "Fantasy",
    "Post Apocalypse": "Post-Apocalyptic",
    "Cyber Punk": "Cyberpunk",
    "Historical Drama": "Historical",
    "Romance Comedy": "Romance",
    "Action Comedy": "Action",
    "Super Power": "Supernatural",
    "Game Based": "Game",
    "Music Idol": "Music & Idol",
    "Sports Drama": "Sports",
    "Military Sci-Fi": "Military",
    "Time-Travel": "Time Travel",
    "Detective Mystery": "Detective"
}

ANIME_GRAPHQL_QUERY = """
query ($id: Int, $search: String, $seasonYear: Int) {
  Media(id: $id, type: ANIME, format_not_in: [MUSIC, MANGA, NOVEL, ONE_SHOT], search: $search, seasonYear: $seasonYear, sort: POPULARITY_DESC) {
    id
    idMal
    title {
      romaji
      english
      native
    }
    type
    format
    status(version: 2)
    description(asHtml: false)
    startDate {
      year
      month
      day
    }
    endDate {
      year
      month
      day
    }
    season
    seasonYear
    episodes
    duration
    chapters
    volumes
    countryOfOrigin
    source
    hashtag
    trailer {
      id
      site
      thumbnail
    }
    updatedAt
    coverImage {
      large
    }
    bannerImage
    genres
    synonyms
    averageScore
    meanScore
    popularity
    trending
    favourites
    studios {
      nodes {
        name
        siteUrl
      }
    }
    isAdult
    nextAiringEpisode {
      airingAt
      timeUntilAiring
      episode
    }
    airingSchedule {
      edges {
        node {
          airingAt
          timeUntilAiring
          episode
        }
      }
    }
    externalLinks {
      url
      site
    }
    siteUrl
  }
}
"""

def normalize_genres(genres: list) -> list:
    """Decorate genres with an emoji, without losing or duplicating any.

    Two bugs lived here:
      * "Shounen" normalises to "Action", so a show tagged both produced
        "👊 Action" twice — and the caption printed the duplicate.
      * Any genre missing from GENRES_EMOJI (Gourmet, Adult Cast, ...) was
        silently dropped, so the posted caption listed fewer genres than
        AniList actually returned.
    Order is preserved and the result is de-duplicated by display name.
    """
    normalized = []
    seen = set()
    for genre in genres or []:
        raw = str(genre or "").strip()
        if not raw:
            continue
        genre_key = GENRE_NORMALIZATION.get(raw, raw)
        emoji = GENRES_EMOJI.get(genre_key)
        label = f"{emoji} {genre_key}" if emoji else genre_key
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(label)
    return normalized


def normalize_status(status) -> str:
    """Turn AniList's SCREAMING_SNAKE enum into something a reader understands.

    The channel post printed "RELEASING"/"FINISHED" because the normalizer that
    title-cases this was unreachable — `get_anidata()` returns AniList's raw
    Media object, but the normalizer expected a wrapped response, so the
    normalisation never ran.
    """
    text = str(status or "").strip()
    if not text:
        return "Unknown"
    pretty = text.replace("_", " ").title()
    return _STATUS_LABELS.get(pretty.upper().replace(" ", "_"), pretty)


_STATUS_LABELS = {
    "RELEASING": "Airing",
    "FINISHED": "Completed",
    "NOT_YET_RELEASED": "Upcoming",
    "CANCELLED": "Cancelled",
    "HIATUS": "On hiatus",
}


def normalize_media(media: dict) -> dict:
    """Normalise a raw AniList Media object, keeping every original key.

    Called on the object `get_anidata()` actually returns. Previously the
    normaliser was only reachable through `_parse_anilist_data()`, which expects
    a {'data': {'Media': ...}} wrapper nothing produced, so channel posts showed
    raw enums and emoji-free genres.
    """
    media = dict(media or {})
    if not media:
        return {}
    media["status"] = normalize_status(media.get("status"))
    media["genres"] = normalize_genres(media.get("genres", []))
    return media

class AniLister:
    #: how many times a 429/5xx response is retried before giving up
    MAX_RETRIES = 3

    def __init__(self, anime_name: str, year: int) -> None:
        self.__api = "https://graphql.anilist.co"
        self.__ani_name = anime_name
        self.__ani_year = year
        self.__vars = {'search': self.__ani_name, 'seasonYear': self.__ani_year}
        # Retry budget. This used to recurse on itself forever: a persistent
        # 429 (or a 5xx outage) meant an unbounded chain of sleeps, each one
        # holding the caller — which is the download queue task — indefinitely.
        self.__retries = 0

    def __update_vars(self, year: bool = True) -> None:
        if year:
            self.__ani_year -= 1
            self.__vars['seasonYear'] = self.__ani_year
        else:
            self.__vars = {'search': self.__ani_name}

    async def post_data(self):
        """POST the query. Never raises on a body that is not JSON.

        AniList sits behind Cloudflare; an outage returns 502/503 with an HTML
        body. `await resp.json()` used to run unconditionally, so the ValueError
        escaped *past* the status-driven retry below and aborted the download
        with a traceback. Parse failures now degrade to an empty body, which
        the caller already handles by status code.
        """
        async with ClientSession() as sess:
            async with sess.post(self.__api, json={'query': ANIME_GRAPHQL_QUERY, 'variables': self.__vars}) as resp:
                try:
                    body = await resp.json()
                except Exception as exc:  # aiohttp.ContentTypeError / ValueError
                    rep_report = getattr(rep, "report", None)
                    if rep_report:
                        await rep.report(
                            f"AniList returned a non-JSON body (HTTP {resp.status}) "
                            f"for {self.__ani_name!r}", "warning", log=False)
                    logger.debug("AniList non-JSON body: %s", exc)
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                return (resp.status, body, resp.headers)

    async def get_anidata(self):
        cache_key = f"{self.__ani_name}:{self.__ani_year}"
        if cache_key in ani_cache:
            return ani_cache[cache_key]
        
        # Try without seasonYear first as it is more robust to find the correct anime
        self.__update_vars(year=False)
        res_code, resp_json, res_heads = await self.post_data()
        
        # If not found, try with the current year and decrement
        if res_code == 404:
            self.__ani_year = datetime.now().year
            self.__vars = {'search': self.__ani_name, 'seasonYear': self.__ani_year}
            res_code, resp_json, res_heads = await self.post_data()
            
            while res_code == 404 and self.__ani_year > 2020:
                self.__update_vars()
                await rep.report(f"AniList Query Name: {self.__ani_name}, Retrying with {self.__ani_year}", "warning", log=False)
                res_code, resp_json, res_heads = await self.post_data()

        # If still 404, try to simplify name (HiAnime often uses double spaces or long strings)
        if res_code == 404:
            # Try splitting by double space or common markers and taking the first part
            simple_name = re.split(r'  | - |: ', self.__ani_name)[0].strip()
            if simple_name != self.__ani_name:
                self.__ani_name = simple_name
                self.__update_vars(year=False)
                res_code, resp_json, res_heads = await self.post_data()
        if res_code == 200:
            data = resp_json.get('data', {}).get('Media', {}) or {}
            # Normalise here — this is the only place callers get their data
            # from, and the emoji/status normaliser used to sit behind a
            # wrapper shape nothing ever produced.
            data = normalize_media(data)
            ani_cache[cache_key] = data
            return data
        elif res_code == 429:
            if self.__retries >= self.MAX_RETRIES:
                await rep.report(
                    f"AniList rate limit persisted after {self.MAX_RETRIES} retries "
                    f"for {self.__ani_name!r} — continuing without metadata",
                    "warning")
                return {}
            self.__retries += 1
            try:
                retry_after = int(float(res_heads.get('Retry-After', 10)))
            except (TypeError, ValueError):
                retry_after = 10
            await asleep(min(max(retry_after, 1), 60) * 1.5)
            return await self.get_anidata()
        elif res_code in [500, 501, 502, 503, 504]:
            if self.__retries >= self.MAX_RETRIES:
                await rep.report(
                    f"AniList server error persisted after {self.MAX_RETRIES} "
                    f"retries for {self.__ani_name!r} — continuing without metadata",
                    "warning")
                return {}
            self.__retries += 1
            await asleep(5)
            return await self.get_anidata()
        await rep.report(f"AniList API Error: {res_code}", "error", log=False)
        return {}

    @handle_logs
    async def _parse_anilist_data(self, data):
        if not data or not data.get("data", {}).get("Media"):
            return {}
        anime = data["data"]["Media"]
        genres = normalize_genres(anime.get("genres", []))
        return {
            "id": anime.get("id"),
            "idMal": anime.get("idMal"),
            "title": anime.get("title", {}),
            "status": anime.get("status", "").replace("_", " ").title(),
            "description": anime.get("description"),
            "startDate": anime.get("startDate", {}),
            "endDate": anime.get("endDate", {}),
            "episodes": anime.get("episodes"),
            "genres": genres,
            "averageScore": anime.get("averageScore"),
            "coverImage": anime.get("coverImage", {})
        }

    @handle_logs
    async def get_anilist_id(self, mal_id: int = None, name: str = None, year: int = None):
        if mal_id:
            variables = {'idMal': mal_id}
        else:
            variables = {'search': name, 'seasonYear': year} if year else {'search': name}

        async with ClientSession() as sess:
            async with sess.post(self.__api, json={'query': ANIME_GRAPHQL_QUERY, 'variables': variables}) as resp:
                res_code = resp.status
                resp_json = await resp.json()
                res_heads = resp.headers

        if res_code == 200 and resp_json.get('data', {}).get('Media'):
            return resp_json['data']['Media']['id']
        elif res_code == 429:
            f_timer = int(res_heads.get('Retry-After', 10))
            await rep.report(f"AniList ID Fetch Rate Limit: Sleeping for {f_timer}s", "error")
            await asleep(f_timer)
            return await self.get_anilist_id(mal_id, name, year)
        await rep.report(f"Failed to fetch AniList ID for {name or mal_id}", "error")
        return None

class TextEditor:
    def __init__(self, name):
        self.__name = name
        self.adata = {}
        self.pdata = parse(name)
        self.anilister = AniLister(self.__name, datetime.now().year)

    async def load_anilist(self):
        cache_names = set()
        # Try different combinations of name to find it on AniList
        for no_s, no_y in [(False, False), (False, True), (True, False), (True, True)]:
            ani_name = await self.parse_name(no_s, no_y)
            if not ani_name or ani_name in cache_names:
                continue
            cache_names.add(ani_name)
            self.anilister._AniLister__ani_name = ani_name
            self.anilister._AniLister__vars['search'] = ani_name
            self.adata = await self.anilister.get_anidata()
            if self.adata:
                break  

    @handle_logs
    async def parse_name(self, no_s=False, no_y=False):
        anime_name = self.pdata.get("anime_title") or self.__name
        anime_season = self.pdata.get("anime_season")
        anime_year = self.pdata.get("anime_year")

        # Clean the name from common patterns that might confuse search
        if anime_name:
            anime_name = re.sub(r'\(TV\)|TV Series|Uncut|Dual Audio|Sub|Dub', '', anime_name, flags=re.I).strip()

        if anime_name:
            pname = str(anime_name)
            if not no_s and anime_season:
                # Handle cases where season is already in the name
                if f"season {anime_season}" not in pname.lower():
                    pname += f" {anime_season}"
            if not no_y and anime_year:
                if str(anime_year) not in pname:
                    pname += f" {anime_year}"
            return pname
        return str(anime_name)

    @handle_logs
    async def get_poster(self):
        """Return the actual AniList cover, never a stock fallback image.

        The old implementation discarded ``coverImage`` and redirected every
        lookup through a generic image host.  AniList's large cover is the
        real artwork; without it, callers can preserve the post with a text
        fallback instead of redirecting to a fabricated image URL.
        """
        cover = (self.adata or {}).get("coverImage") or {}
        if isinstance(cover, str):
            poster = cover
        elif isinstance(cover, dict):
            poster = cover.get("large") or cover.get("medium") or cover.get("color") or ""
        else:
            poster = ""
        if isinstance(poster, str) and poster.startswith(("https://", "http://")):
            return poster
        # A numeric AniList id is not an image URL.  Never invent one (or a
        # stock placeholder): callers can send a text post when no real cover
        # was returned by AniList.
        return None
