"""HentaiStream.tv adult adapter (key ``hstreamtv``).

HentaiStream is a Next.js site.  Listing/search pages link series as
``/watch/<slug>/`` and episodes as ``/watch/<slug>/episode-<n>/``.  The
episode player is an iframe to ``/player/?series=<slug>&episode=<ep>`` which
loads its stream from the public JSON API
``/api/public/v1/player/source?series=...&episode=...``.  This adapter calls
that API directly and returns its HLS sources.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urljoin, urlsplit

from .. import anime_sites as _core

BASE = "https://hentaistream.tv"
_SOURCE = "HentaiStream.tv"
_EP_RX = re.compile(r"/episode-(\d+(?:\.\d+)?)/?$", re.I)


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select('a[href^="/watch/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if _EP_RX.search(href):
            continue
        title = _core._clean(anchor.get_text(" ", strip=True))
        if not title or len(title) < 2:
            continue
        key = href.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "id": f"hstreamtv:{href}",
            "title": title,
            "url": href,
            "cover": "",
            "source": _SOURCE,
            "type": "HENTAI",
            "adult": True,
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1].replace("-", " ").title()
    og = soup.select_one('meta[property="og:image"]')
    cover = og.get("content", "") if og else ""
    episodes, seen = [], set()
    base_path = urlsplit(url).path.rstrip("/") + "/episode-"
    for anchor in soup.select('a[href*="/episode-"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if not urlsplit(href).path.startswith(base_path):
            continue
        match = _EP_RX.search(urlsplit(href).path)
        if not match or href.rstrip("/") in seen:
            continue
        num = match.group(1)
        seen.add(href.rstrip("/"))
        episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        return None
    info = {"id": f"hstreamtv:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    parts = urlsplit(ep_url)
    match = _EP_RX.search(parts.path)
    segments = [seg for seg in parts.path.split("/") if seg]
    if not match or len(segments) < 2:
        return []
    slug = segments[1]
    episode = f"episode-{match.group(1)}"
    response = _core._get(
        BASE + "/api/public/v1/player/source", base=ep_url, timeout=14,
        params={"series": slug, "episode": episode},
        headers={"Accept": "application/json", "Referer": ep_url},
    )
    if not response or response.status_code != 200:
        return []
    try:
        payload = response.json()
    except ValueError:
        return []
    data = (payload or {}).get("data") or {}
    found = []
    for source in data.get("sources") or []:
        if isinstance(source, dict) and source.get("src"):
            found.append(str(source["src"]))
    if data.get("embed"):
        found.append(str(data["embed"]))
    return list(dict.fromkeys(found))[:8]


site = _core.Site(
    key="hstreamtv",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hstreamtv",
    base_url=BASE,
)
