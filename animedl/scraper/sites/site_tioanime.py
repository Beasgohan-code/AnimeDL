"""TioAnime (tioanime.com) Spanish anime adapter.

Search uses ``/directorio?q=`` and returns ``article.anime`` cards.  Series
pages publish the episode numbers as a JS array ``var episodes = [...]``;
episode pages publish the server list as ``var videos = [["Server","url",...]]``.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://tioanime.com"
_SOURCE = "TioAnime"
_EPISODES_RX = re.compile(r"var\s+episodes\s*=\s*(\[[^\]]*\])")
_VIDEOS_RX = re.compile(r"var\s+videos\s*=\s*(\[.*?\]);", re.S)


def search(query: str):
    response = _core._get(BASE + "/directorio", base=BASE + "/", params={"q": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for card in soup.select("article.anime"):
        link = card.select_one('a[href^="/anime/"]')
        if not link:
            continue
        href = urljoin(BASE + "/", link.get("href") or "")
        if href in seen:
            continue
        title_node = card.select_one("h3.title, .title")
        title = _core._clean(title_node.get_text()) if title_node else _core._clean(link.get("title"))
        if not title or len(title) < 2:
            continue
        img = card.select_one("img")
        cover = (img.get("src") or img.get("data-src") or "") if img else ""
        if cover and not cover.startswith("http"):
            cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"tioanime:{href}",
            "title": title,
            "url": href,
            "cover": cover,
            "source": _SOURCE,
            "type": "ANIME",
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    text = response.text
    soup = _core._soup(text)
    node = soup.select_one("h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    slug = url.rstrip("/").split("/")[-1]
    numbers = []
    match = _EPISODES_RX.search(text)
    if match:
        try:
            numbers = json.loads(match.group(1))
        except ValueError:
            numbers = []
    episodes = []
    for number in numbers:
        num = str(number)
        episodes.append({"num": num, "title": f"Episodio {num}", "url": f"{BASE}/ver/{slug}-{num}"})
    if not episodes:
        for anchor in soup.select('a[href^="/ver/"]'):
            href = urljoin(BASE + "/", anchor.get("href") or "")
            tail = href.rstrip("/").split("-")[-1]
            if tail.replace(".", "", 1).isdigit():
                episodes.append({"num": tail, "title": _core._clean(anchor.get_text()) or f"Episodio {tail}", "url": href})
    if not episodes:
        return None
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"], meta[name="twitter:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"tioanime:{url}", "title": title, "cover": cover, "episodes": episodes}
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
            for entry in json.loads(match.group(1)):
                if isinstance(entry, list) and len(entry) > 1 and str(entry[1]).startswith("http"):
                    found.append(str(entry[1]))
        except ValueError:
            pass
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="tioanime",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="tioanime",
    base_url=BASE,
)
