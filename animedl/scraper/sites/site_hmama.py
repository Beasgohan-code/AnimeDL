"""HentaiMama (hentaimama.io) dedicated adapter.

HentaiMama runs a WordPress/Dooplay theme.  Search uses ``/?s=``; shows live at
``/tvshows/<slug>/`` and episodes at ``/episodes/<slug>-episode-<n>/``.  Episode
players are loaded through the theme's ``get_player_contents`` admin-ajax action,
which returns a JSON array of iframe snippets.
"""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaimama.io"
_SOURCE = "HentaiMama"
_EP_RX = re.compile(r"episode[- ]?(\d+(?:\.\d+)?)", re.I)
_POST_ID_RX = re.compile(r"a:\s*['\"](\d+)['\"]")
_IFRAME_RX = re.compile(r'<iframe[^>]+src=["\']([^"\']+)["\']', re.I)


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select('a[href*="/tvshows/"]'):
        href = urljoin(BASE + "/", link.get("href") or "")
        if href in seen or href.rstrip("/") == BASE + "/tvshows":
            continue
        title = _core._clean(link.get("title") or link.get_text(" ", strip=True))
        if not title or len(title) < 2:
            continue
        img = link.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hmama:{href}", "title": title, "url": href, "cover": cover,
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
    episodes, seen = [], set()
    for anchor in soup.select('a[href*="/episodes/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        match = _EP_RX.search(href) or _EP_RX.search(_core._clean(anchor.get_text(" ", strip=True)))
        if not match:
            continue
        num = match.group(1)
        if any(row["num"] == num for row in episodes):
            continue
        seen.add(href)
        episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        episodes = [{"num": "1", "title": title, "url": url}]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hmama:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    match = _POST_ID_RX.search(response.text)
    if not match:
        return _core._streams_from_html(response.text, ep_url)[:12]
    post_id = match.group(1)
    found = []
    for index in (1, 5, 3):
        post = _core._post(
            BASE + "/wp-admin/admin-ajax.php", base=ep_url, timeout=12,
            data={"action": "get_player_contents", "a": post_id, "i": str(index)},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        if not post or post.status_code != 200:
            continue
        try:
            parts = json.loads(post.text)
        except ValueError:
            continue
        if not isinstance(parts, list):
            continue
        for snippet in parts:
            if not isinstance(snippet, str) or "<iframe" not in snippet:
                continue
            for iframe_match in _IFRAME_RX.finditer(snippet):
                src = html.unescape(iframe_match.group(1).strip())
                if src.startswith("//"):
                    src = "https:" + src
                if src.startswith("http"):
                    found.append(src)
        if found:
            break
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="hmama", name=_SOURCE, adult=True, search=search, series=series,
    sources=sources, prefix="hmama", base_url=BASE,
)
