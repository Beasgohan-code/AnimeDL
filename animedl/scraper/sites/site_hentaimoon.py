"""Hentai-Moon (hentai-moon.com) adult video adapter (key ``hmoon``).

Search uses ``/search/?q=`` and returns ``/videos/<id>/<slug>/`` cards with
the clean title in the anchor ``title`` attribute.  Watch pages carry a
KVS-style ``flashvars`` block whose ``video_url`` is the tokenised MP4.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentai-moon.com"
_SOURCE = "Hentai-Moon"
_VIDEO_URL_RX = re.compile(r"video_url\s*:\s*['\"](https?://[^'\"]+)['\"]")
_CONTENT_URL_RX = re.compile(r'"contentUrl"\s*:\s*"([^"]+)"')


def search(query: str):
    response = _core._get(BASE + "/search/", base=BASE + "/", params={"q": query}, timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select('a[href*="/videos/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        title = _core._clean(anchor.get("title"))
        if not title:
            img = anchor.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
        if not title or len(title) < 2:
            continue
        img = anchor.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-original") or img.get("src") or ""
            if cover.startswith("data:"):
                cover = img.get("data-original") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hmoon:{href}",
            "title": title,
            "url": href,
            "cover": cover,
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
    title = _core._clean(node.get_text()) if node else ""
    if not title:
        og = soup.select_one('meta[property="og:title"]')
        title = _core._clean(og.get("content")) if og else url.rstrip("/").split("/")[-1]
    og_img = soup.select_one('meta[property="og:image"]')
    cover = og_img.get("content", "") if og_img else ""
    match = re.search(r"-ep\.?\s*(\d+(?:\.\d+)?)", title, re.I)
    num = match.group(1) if match else "1"
    episodes = [{"num": num, "title": title, "url": url}]
    info = {"id": f"hmoon:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    text = response.text
    found = []
    for rx in (_VIDEO_URL_RX, _CONTENT_URL_RX):
        for match in rx.finditer(text):
            url = match.group(1).replace("\\/", "/")
            if url.startswith("http"):
                found.append(url)
    found.extend(_core._streams_from_html(text, ep_url))
    return list(dict.fromkeys(found))[:8]


site = _core.Site(
    key="hmoon",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hmoon",
    base_url=BASE,
)
