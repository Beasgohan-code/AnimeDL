"""HentaiVideo.tv adult video adapter (key ``hvideotv``).

Search uses the WordPress REST search endpoint
(``/wp-json/wp/v2/search?subtype=post``).  Watch pages store the direct MP4
in ``meta[itemprop="url"]`` and a ``<video><source>`` element; this adapter
reads both and falls back to the shared stream scanner.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://www.hentaivideo.tv"
_SOURCE = "HentaiVideo.tv"


def search(query: str):
    response = _core._get(
        BASE + "/wp-json/wp/v2/search", base=BASE + "/", timeout=14,
        params={"search": query, "subtype": "post", "per_page": 20},
        headers={"Accept": "application/json"},
    )
    if not response or response.status_code != 200:
        return []
    try:
        data = response.json()
    except ValueError:
        return []
    rows = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        href = str(item.get("url") or "")
        title = _core._clean(re.sub(r"<[^>]+>", "", str(item.get("title") or "")))
        if not href.startswith("http") or not title or len(title) < 2:
            continue
        rows.append({
            "id": f"hvideotv:{href}",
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
    node = soup.select_one(".video-title h1, h1")
    title = _core._clean(node.get_text()) if node else ""
    if not title:
        og = soup.select_one('meta[property="og:title"]')
        title = _core._clean(og.get("content")) if og else url.rstrip("/").split("/")[-1]
    og_img = soup.select_one('meta[property="og:image"]')
    cover = og_img.get("content", "") if og_img else ""
    episodes = [{"num": "1", "title": title, "url": url}]
    info = {"id": f"hvideotv:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    meta = soup.select_one('meta[itemprop="url"]')
    if meta and meta.get("content"):
        found.append(meta.get("content"))
    for node in soup.select("video source[src], video[src]"):
        src = node.get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    found = [u for u in found if u.rstrip("/") != ep_url.rstrip("/")]
    return list(dict.fromkeys(found))[:8]


site = _core.Site(
    key="hvideotv",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hvideotv",
    base_url=BASE,
)
