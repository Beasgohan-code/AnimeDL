"""HentaiGasm (hentaigasm.com) dedicated adapter.

HentaiGasm is a WordPress site with single-page episodes: search uses ``/?s=``
and video pages embed a JW Player ``file: "https://...mp4"`` URL.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaigasm.com"
_SOURCE = "HentaiGasm"
_SKIP = ("/genre/", "/tag/", "/category/", "/author/", "/page/", "/wp-", "/feed/", "?")


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select(".item a.clip-link[href], .item .title a[href]"):
        href = urljoin(BASE + "/", link.get("href") or "")
        if not href.startswith(BASE + "/") or href.rstrip("/") == BASE:
            continue
        if any(token in href for token in _SKIP):
            continue
        title = _core._clean(link.get("title") or link.get_text(" ", strip=True))
        if not title or len(title) < 3:
            img = link.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
        if not title or len(title) < 3:
            continue
        if href in seen:
            continue
        img = link.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hgasm:{href}", "title": title, "url": href, "cover": cover,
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
    nodes = soup.select("h1")
    node = soup.select_one("h1.entry-title")
    if node is None and nodes:
        node = nodes[-1]
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hgasm:{url}", "title": title, "cover": cover,
            "episodes": [{"num": "1", "title": title, "url": url}]}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    found = []
    for match in re.finditer(r'file\s*:\s*["\']([^"\']+\.mp4[^"\']*)["\']', response.text, re.I):
        src = match.group(1).strip()
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="hgasm", name=_SOURCE, adult=True, search=search, series=series,
    sources=sources, prefix="hgasm", base_url=BASE,
)
