"""HentaiPulse.com adapter (distinct from the legacy HentaiPulse.net key).

HentaiPulse.com is a WordPress site: search uses ``/?s=``, posts live under
``/hentai-videos/<slug>/`` and the player is an embedded iframe (typically
Pornhub).  The module keeps only the real player embed and filters ad frames.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaipulse.com"
_SOURCE = "HentaiPulse.com"
_AD_EMBEDS = ("adtng.com", "juicyads", "exoclick", "magsrv", "popads", "adsterra",
              "trafficjunky", "hilltopads", "googletagmanager", "google.com/recaptcha")


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select('article.thumb-block a[href*="/hentai-videos/"], a[href*="/hentai-videos/"]'):
        href = urljoin(BASE + "/", link.get("href") or "")
        if "/category/" in href or "/tag/" in href or "/blog/" in href:
            continue
        if href in seen or href.rstrip("/") == BASE + "/hentai-videos":
            continue
        title = _core._clean(link.get("title") or link.get_text(" ", strip=True))
        title = re.sub(r"^\d+:\d+\s*", "", title).strip()
        if not title or len(title) < 3:
            img = link.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
        if not title or len(title) < 3:
            continue
        img = link.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hentaipulse:{href}", "title": title, "url": href,
            "cover": cover, "source": _SOURCE,
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1.entry-title, h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hentaipulse:{url}", "title": title, "cover": cover,
            "episodes": [{"num": "1", "title": title, "url": url}]}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for iframe in soup.select("iframe[src]"):
        src = (iframe.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        low = src.lower()
        if not src.startswith("http") or any(ad in low for ad in _AD_EMBEDS):
            continue
        found.append(src)
    for extra in _core._streams_from_html(response.text, ep_url):
        if not any(ad in extra.lower() for ad in _AD_EMBEDS):
            found.append(extra)
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="hentaipulse", name=_SOURCE, adult=True, search=search, series=series,
    sources=sources, prefix="hentaipulse", base_url=BASE,
)
