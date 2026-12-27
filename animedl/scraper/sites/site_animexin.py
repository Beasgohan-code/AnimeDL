"""AnimeXin (animexin.dev) donghua adapter.

AnimeXin runs the WordPress "animestream" theme.  Search cards are
``.listupd article.bs .bsx > a.tip[title]``.  Series pages list episode posts
with ``-episode-<n>`` slugs.  Episode pages render a server ``<select>`` whose
option values are base64-encoded ``<iframe>`` snippets; decoding them yields
the real embed URLs.
"""
from __future__ import annotations

import base64
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://animexin.dev"
_SOURCE = "AnimeXin"
_EP_RX = re.compile(r"episode[- ]?(\d+(?:\.\d+)?)", re.I)
_IFRAME_SRC = re.compile(r'src=["\']([^"\']+)["\']', re.I)


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for card in soup.select(".listupd article.bs, .listupd .bs"):
        link = card.select_one(".bsx > a.tip[href], .bsx a[href]")
        if not link:
            continue
        href = urljoin(BASE + "/", link.get("href") or "")
        if href in seen:
            continue
        title = _core._clean(link.get("title")) or _core._clean(link.get_text())
        if not title or len(title) < 2:
            continue
        img = card.select_one(".limit img, img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("data-lazy-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        kind_node = card.select_one(".typez")
        kind = _core._clean(kind_node.get_text()) if kind_node else "ANIME"
        seen.add(href)
        rows.append({
            "id": f"animexin:{href}",
            "title": title,
            "url": href,
            "cover": cover,
            "source": _SOURCE,
            "type": kind or "ANIME",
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
    episodes, seen = [], set()
    for anchor in soup.select('a[href*="episode"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen or href.rstrip("/") == url.rstrip("/"):
            continue
        label = _core._clean(anchor.get_text(" ", strip=True))
        match = _EP_RX.search(href) or _EP_RX.search(label)
        if not match:
            continue
        num = match.group(1)
        if num in {row["num"] for row in episodes}:
            continue
        seen.add(href)
        episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        # Single movies publish the player on the series page itself.
        if soup.select_one("select option[value], iframe[src]"):
            episodes = [{"num": "1", "title": title, "url": url}]
        else:
            return None
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"animexin:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for option in soup.select("select option[value]"):
        raw = (option.get("value") or "").strip()
        if len(raw) < 24:
            continue
        try:
            padded = raw + "=" * (-len(raw) % 4)
            html = base64.b64decode(padded).decode("utf-8", "ignore")
        except Exception:
            continue
        for match in _IFRAME_SRC.finditer(html):
            src = match.group(1).strip()
            if src.startswith("//"):
                src = "https:" + src
            if src.startswith("http"):
                found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:16]


site = _core.Site(
    key="animexin",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="animexin",
    base_url=BASE,
)
