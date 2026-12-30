"""AnimeFLV.at Spanish adapter.

The current AnimeFLV WordPress theme exposes a REST search endpoint
``/wp-json/animeflv/v1/search?q=&limit=``.  Anime pages embed
``var episodes = [[num, id, url, thumb], ...]`` and episode pages embed
``var videos = [{"server":..., "title":..., "code":...}, ...]``.
"""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://animeflv.at"
_SOURCE = "AnimeFLV.at"
_EPISODES_RX = re.compile(r"var\s+episodes\s*=\s*(\[\[.*?\]\])\s*;", re.S)
_VIDEOS_RX = re.compile(r"var\s+videos\s*=\s*(\[.*?\])\s*;", re.S)


def search(query: str):
    response = _core._get(BASE + "/wp-json/animeflv/v1/search", base=BASE + "/",
                          params={"q": query, "limit": 20}, timeout=14,
                          headers={"Accept": "application/json"})
    if not response or response.status_code != 200:
        return []
    try:
        data = response.json()
    except ValueError:
        return []
    rows, seen = [], set()
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        href = urljoin(BASE + "/", str(item.get("url") or ""))
        if not href or href in seen:
            continue
        title = html.unescape(_core._clean(str(item.get("title") or "")))
        if not title:
            continue
        cover = str(item.get("cover") or "")
        if cover and not cover.startswith("http"):
            cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"animeflv_at:{href}", "title": title, "url": href,
            "cover": cover, "source": _SOURCE,
            "type": str(item.get("type_label") or item.get("type") or "ANIME").upper(),
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    info_match = re.search(r'var\s+anime_info\s*=\s*(\[.*?\])\s*;', response.text, re.S)
    title = ""
    if info_match:
        try:
            info_row = json.loads(info_match.group(1))
            if isinstance(info_row, list) and len(info_row) > 1:
                title = html.unescape(_core._clean(str(info_row[1])))
        except ValueError:
            pass
    if not title:
        node = soup.select_one("h1.Title, .Title, h1")
        title = html.unescape(_core._clean(node.get_text())) if node else url.rstrip("/").split("/")[-1]
    episodes = []
    match = _EPISODES_RX.search(response.text)
    if match:
        try:
            rows = json.loads(match.group(1))
        except ValueError:
            rows = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 3:
                continue
            num = str(row[0])
            href = str(row[2])
            if not href.startswith("http"):
                href = urljoin(BASE + "/", href)
            episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    if not episodes:
        for anchor in soup.select('a[href*="/ver/"]'):
            href = urljoin(BASE + "/", anchor.get("href") or "")
            found = re.search(r"-(\d+(?:\.\d+)?)/?$", href)
            num = found.group(1) if found else str(len(episodes) + 1)
            if any(row["url"] == href for row in episodes):
                continue
            episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        return None
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"animeflv_at:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    found = []
    match = _VIDEOS_RX.search(response.text)
    if match:
        try:
            videos = json.loads(match.group(1))
        except ValueError:
            videos = []
        for item in videos:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            if code.startswith("//"):
                code = "https:" + code
            if code.startswith("http"):
                found.append(code)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:16]


site = _core.Site(
    key="animeflv_at", name=_SOURCE, adult=False, search=search, series=series,
    sources=sources, prefix="animeflv_at", base_url=BASE,
)
