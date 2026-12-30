"""HentaiCity (hentaicity.com) dedicated adapter.

HentaiCity uses ``/search/1/<q>`` for search; result cards expose
``a.video-title`` links under ``/click/.../video/...`` which redirect to the
canonical ``/video/<slug>.html`` page.  Video pages list an HLS master manifest
and progressive mp4 sources in ``<video>``/``<source>`` tags.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://www.hentaicity.com"
_SOURCE = "HentaiCity"


def _canonical(href: str) -> str:
    if "/video/" in href:
        return BASE + "/video/" + href.split("/video/", 1)[1].split("?", 1)[0]
    return urljoin(BASE + "/", href)


def search(query: str):
    response = _core._get(f"{BASE}/search/1/{query}", base=BASE + "/", timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select("a.video-title[href]"):
        raw = link.get("href") or ""
        if "/video/" not in raw:
            continue
        href = _canonical(raw)
        if href in seen:
            continue
        title = _core._clean(link.get("title") or link.get_text(" ", strip=True))
        if not title or len(title) < 3:
            continue
        card = link.find_parent(class_="outer-item") or link.parent
        cover = ""
        if card is not None:
            img = card.select_one("img")
            if img:
                cover = img.get("src") or img.get("data-src") or ""
                if cover and not cover.startswith("http"):
                    cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hcity:{href}", "title": title, "url": href, "cover": cover,
            "source": _SOURCE,
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1, .video-title")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hcity:{url}", "title": title, "cover": cover,
            "episodes": [{"num": "1", "title": title, "url": url}]}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for node in soup.select("video source[src], video[src], source[src]"):
        src = (node.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            found.append(src)
    for match in re.finditer(r'https?://hls\.hentaicity\.com/[^"\'\s<>]+\.m3u8[^"\'\s<>]*', response.text):
        found.append(match.group(0))
    for extra in _core._streams_from_html(response.text, ep_url):
        if any(ch in extra for ch in ('"', "'", " ", "\\")):
            continue
        found.append(extra)
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="hcity", name=_SOURCE, adult=True, search=search, series=series,
    sources=sources, prefix="hcity", base_url=BASE,
)
