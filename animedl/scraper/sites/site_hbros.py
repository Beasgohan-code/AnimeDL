"""HentaiBros (hentaibros.net) dedicated adapter.

HentaiBros runs a WordPress/RetroTube theme.  Search uses ``/?s=``; video pages
carry a ``data-item`` attribute containing a JSON object with ``sources`` (and
sometimes multiple ``data-video-id`` tabs).
"""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaibros.net"
_SOURCE = "HentaiBros"
_SKIP = ("/genre/", "/tag/", "/category/", "/page/", "/wp-", "/feed/", "/anime/",
         "/hentai-list/", "/genres/", "?")


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select("article.loop-video a[href], article.thumb-block a[href]"):
        href = urljoin(BASE + "/", link.get("href") or "")
        if not href.startswith(BASE + "/") or href.rstrip("/") == BASE:
            continue
        if any(token in href for token in _SKIP):
            continue
        title = _core._clean(link.get("title") or link.get_text(" ", strip=True))
        title = re.sub(r"^\d+:\d+\s*", "", title).strip()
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
            "id": f"hbros:{href}", "title": title, "url": href, "cover": cover,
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
    node = soup.select_one("h1.entry-title, h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hbros:{url}", "title": title, "cover": cover,
            "episodes": [{"num": "1", "title": title, "url": url}]}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def _data_items(text: str):
    for match in re.finditer(r'data-item=(?:"([^"]+)"|\'([^\']+)\')', text):
        raw = html.unescape(match.group(1) or match.group(2) or "")
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    found = []
    for item in _data_items(response.text):
        for source in item.get("sources") or []:
            if isinstance(source, dict):
                src = str(source.get("src") or "").strip()
                if src.startswith("//"):
                    src = "https:" + src
                if src.startswith("http"):
                    found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="hbros", name=_SOURCE, adult=True, search=search, series=series,
    sources=sources, prefix="hbros", base_url=BASE,
)
