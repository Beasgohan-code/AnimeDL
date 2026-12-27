"""HentaiAnime.tv adult video adapter (key ``hanimetv``).

WordPress tube site.  Search results are ``.video_pic > a[title]`` cards;
watch pages expose the direct MP4 in ``<video><source src=...>`` and the
schema.org ``itemprop="url"`` meta tag.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://www.hentaianime.tv"
_SOURCE = "HentaiAnime.tv"


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select(".video_pic a[href], .videopost a[href], .video-item a[href]"):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen or href.rstrip("/") == BASE:
            continue
        title = _core._clean(anchor.get("title"))
        title = re.sub(r"\s*\|\s*HentaiAnime\.tv\s*$", "", title, flags=re.I)
        if not title:
            img = anchor.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
            title = re.sub(r"\s*\|\s*HentaiAnime\.tv\s*$", "", title, flags=re.I)
        if not title or len(title) < 2:
            continue
        img = anchor.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hanimetv:{href}",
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
    node = soup.select_one(".video-title h1, h1")
    title = _core._clean(node.get_text()) if node else ""
    title = re.sub(r"\s*\|\s*HentaiAnime\.tv\s*$", "", title, flags=re.I)
    if not title:
        og = soup.select_one('meta[property="og:title"]')
        title = _core._clean(og.get("content")) if og else url.rstrip("/").split("/")[-1]
    cover = ""
    for selector in ('meta[property="og:image"]', 'meta[itemprop="thumbnailUrl"]'):
        meta = soup.select_one(selector)
        if meta and meta.get("content"):
            cover = meta.get("content")
            break
    episodes = [{"num": "1", "title": title, "url": url}]
    info = {"id": f"hanimetv:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for source in soup.select("video source[src], video[src]"):
        src = source.get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            found.append(src)
    meta = soup.select_one('meta[itemprop="url"], meta[property="og:video"]')
    if meta and meta.get("content"):
        found.append(meta.get("content"))
    found.extend(_core._streams_from_html(response.text, ep_url))
    found = [u for u in found if u.rstrip("/") != ep_url.rstrip("/")]
    return list(dict.fromkeys(found))[:8]


site = _core.Site(
    key="hanimetv",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hanimetv",
    base_url=BASE,
)
