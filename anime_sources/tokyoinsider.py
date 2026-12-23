# ============================================================================
#  AnimeDL — TokyoInsider source (direct-file downloads)
# ============================================================================
#  Python port of GDjkhp/otaku-watcher-contrib (WTFPL) tokyo_insider scraper,
#  adapted to the AnimeDL provider engine:
#    - search via the /anime/list index page (24h in-process cache), fuzzy
#      matched with stdlib difflib (upstream uses thefuzz — no new dependency)
#    - TV episodes parsed from /episode/N links on the anime page; movies
#      fall back to /movie/1
#    - resolve returns the newest direct-file links (quality parsed from the
#      finfo blocks, e.g. "1280x720" → "720p")
#
#  Best-effort provider: tokyoinsider.com serves direct MP4/MKV files, so no
#  m3u8/DRM machinery is involved — download_stream handles it as a plain file.
# ============================================================================

import re
import time
from datetime import datetime
from difflib import SequenceMatcher
from html import escape as _escape
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from anime_sources.base import (
    http_session, tls_get,
    BaseProvider, Episode, ResolvedEpisode, SearchResult, SourceError,
    Stream, DEFAULT_UA,
)

BASE = "https://www.tokyoinsider.com"

_LIST_TTL = 86400  # 24h
_list_cache = {"at": 0.0, "items": []}

_EP_HREF_RE = re.compile(
    r'href=["\']([^"\']*?episode/(\d+)(?:\?[^"\']*)?)["\']', re.I
)
_MOVIE_HREF_RE = re.compile(
    r'href=["\']([^"\']*?movie/1(?:\?[^"\']*)?)["\']', re.I
)
_SIZE_RE = re.compile(r"([0-9.]+)\s*(MB|GB)", re.I)
_RES_RE = re.compile(r"(\d{3,4})x(\d{3,4})")


def _normalize_path(value) -> str:
    """Return a series/episode path for every supported URL form."""
    raw = str(value or "").strip()
    if raw.startswith("tokyoinsider://"):
        raw = raw[len("tokyoinsider://"):]
    if raw.startswith(BASE):
        raw = raw[len(BASE):]
    elif raw.startswith(("http://", "https://")):
        raw = urlsplit(raw).path
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    if not raw.startswith("/"):
        raw = "/" + raw
    return raw.rstrip("/") or "/"


def _date_key(value: str) -> float:
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            continue
    return 0.0


def _score(name: str, query: str) -> float:
    """Best of full-string and partial match (upstream used partial ratio)."""
    n, q = name.lower(), query.lower()
    full = SequenceMatcher(None, n, q).ratio()
    m = SequenceMatcher(None, q, n).find_longest_match(0, len(q), 0, len(n))
    partial = m.size / max(1, len(q))
    return max(full, partial)


class TokyoInsiderSource(BaseProvider):
    id = "tokyoinsider"
    name = "TokyoInsider"

    def _get(self, url: str) -> str:
        resp = tls_get(
            url,
            headers={"User-Agent": DEFAULT_UA, "Referer": BASE + "/"},
            timeout=(6, 20),
        )
        return resp.text
    # ------------------------------------------------------------ index list
    def _anime_list(self) -> list:
        now = time.time()
        if _list_cache["items"] and now - _list_cache["at"] < _LIST_TTL:
            return _list_cache["items"]
        soup = BeautifulSoup(self._get(f"{BASE}/anime/list"), "html.parser")
        items = []
        for div in soup.find_all("div", class_=["c_h2", "c_h2b"]):
            a = div.find("a")
            if a and a.get("href"):
                items.append((a.get_text(strip=True), a["href"]))
        if items:
            _list_cache["at"] = now
            _list_cache["items"] = items
        return items

    # ---------------------------------------------------------------- search
    def search(self, query: str) -> list:
        query = query.strip().lower()
        scored = []
        for name, href in self._anime_list():
            score = _score(name, query)
            if score >= 0.45:
                scored.append((score, name, href))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            SearchResult(
                id=href,
                title=name,
                provider=self.id,
                type="TV" if "(tv)" in name.lower() else "Movie",
            )
            for _, name, href in scored[:10]
        ]

    # -------------------------------------------------------------- episodes
    def episodes(self, anime_id: str) -> list:
        anime_path = _normalize_path(anime_id)
        page = self._get(f"{BASE}{anime_path}")
        links = {int(m.group(2)): urljoin(BASE, m.group(1))
                 for m in _EP_HREF_RE.finditer(page)}
        if links:
            return [
                Episode(number=str(n), url=links[n], title=f"Episode {n}")
                for n in sorted(links)
            ]
        # Only turn a page into a movie when the page actually identifies a
        # movie.  A layout change on a TV page must not download episode 1 of
        # an unrelated movie URL.
        movie_link = _MOVIE_HREF_RE.search(page)
        is_movie_path = re.search(r"/movie(?:/|$)", anime_path, re.I)
        if not is_movie_path and not movie_link:
            raise SourceError("TokyoInsider: no episode links on anime page")
        movie_url = urljoin(BASE, movie_link.group(1)) if movie_link else (
            f"{BASE}{anime_path}/movie/1"
        )
        return [Episode(number="1", url=movie_url, title="Movie")]

    # --------------------------------------------------------------- resolve
    def resolve(self, anime_id: str, ep_num: str = None, season: str = "1",
                mode: str = "sub") -> ResolvedEpisode:
        """Resolve both provider-engine URLs and the legacy positional form.

        The common engine calls ``resolve(url)`` or ``resolve(url, "dub")``;
        older TokyoInsider callers used ``resolve(anime_id, ep_num, season)``.
        Accept both without making the downloader special-case this provider.
        """
        if ep_num in ("sub", "dub", "raw"):
            mode, ep_num = ep_num, None
        raw = _normalize_path(anime_id)
        path_match = re.search(r"/(?:episode|movie)/([0-9.]+)(?:[/?#]|$)", raw, re.I)
        if ep_num is None:
            ep_num = path_match.group(1) if path_match else "1"
        movie = bool(re.search(r"/movie(?:/|$)", raw, re.I)) or ep_num == "movie"
        anime_path = re.sub(
            r"/(?:episode|movie)/[0-9.]+.*$", "", raw, flags=re.I
        ).rstrip("/")
        if not anime_path:
            anime_path = "/"
        if movie:
            page_url = f"{BASE}{anime_path}/movie/1"
        else:
            page_url = f"{BASE}{anime_path}/episode/{ep_num}"

        soup = BeautifulSoup(self._get(page_url), "html.parser")
        inner = soup.find("div", id="inner_page")
        if not inner:
            raise SourceError("TokyoInsider: page layout changed (#inner_page missing)")

        candidates = []  # (sortkey datetime-str, quality, size, href)
        for div in inner.find_all("div", recursive=False):
            text = str(div)
            if "finfo" not in text:
                continue
            a_tags = div.find_all("a")
            if not a_tags:
                continue
            href = a_tags[-1].get("href") or ""
            if not href:
                continue
            href = urljoin(BASE, href)
            div_text = div.get_text(" ", strip=True)
            m = _RES_RE.search(div_text)
            if m:
                quality = f"{m.group(2)}p"
            else:
                m = re.search(r"\b(\d{3,4})p\b", div_text, re.I)
                quality = f"{m.group(1)}p" if m else "auto"
            ms = _SIZE_RE.search(div_text)
            size = f"{ms.group(1)}{ms.group(2)}" if ms else ""
            mdate = re.search(r"(\d{2}/\d{2}/(?:\d{2}|\d{4}))", div_text)
            date_key = _date_key(mdate.group(1)) if mdate else 0.0
            candidates.append((date_key, quality, size, href))

        if not candidates:
            raise SourceError("TokyoInsider: no download links on the page")

        # Newest links first.  Parse dates instead of comparing their strings,
        # and deduplicate before taking the three-link limit.
        candidates.sort(key=lambda x: x[0], reverse=True)
        seen, streams = set(), []
        for _, quality, size, href in candidates:
            if href in seen:
                continue
            seen.add(href)
            streams.append(Stream(url=href, quality=quality, audio="sub"))
            if len(streams) >= 3:
                break

        return ResolvedEpisode(
            title=anime_path.strip("/").split("/")[-1].replace("-", " ").title(),
            ep_num=str(ep_num),
            season=season,
            streams=streams,
        )
