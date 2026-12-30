"""HiAnime.io adapter.

HiAnime's current public mirror splits its pages across two hosts:
``hianime.io`` serves search (``/filter.php?search=``) and detail pages
(``/detail/<slug>-<id>``), while the "Watch now" button points at
``hianime.si/watch/<slug>/<episode-id>``.  Watch pages list sibling episodes and
embed a ``megaplay.buzz/stream/...`` iframe.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hianime.io"
WATCH_BASE = "https://hianime.si"
_SOURCE = "HiAnime.io"


def search(query: str):
    response = _core._get(BASE + "/filter.php", base=BASE + "/",
                          params={"search": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select('a[href*="/detail/"]'):
        href = urljoin(BASE + "/", link.get("href") or "")
        if href in seen:
            continue
        title = _core._clean(link.get_text(" ", strip=True))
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
            "id": f"hianime_io:{href}", "title": title, "url": href,
            "cover": cover, "source": _SOURCE, "type": "ANIME",
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1, .anisc-detail h1, .film-name")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    watch = soup.select_one('a[href*="/watch/"]')
    episodes, seen = [], set()
    if watch:
        watch_url = urljoin(BASE + "/", watch.get("href") or "")
        wresp = _core._get(watch_url, base=watch_url, timeout=15)
        if wresp and wresp.status_code == 200:
            wsoup = _core._soup(wresp.text)
            base_path = watch_url.split("/watch/", 1)[-1].split("/", 1)[0]
            for anchor in wsoup.select('a[href*="/watch/"]'):
                href = urljoin(watch_url, anchor.get("href") or "")
                if f"/watch/{base_path}/" not in href:
                    continue
                ep_id = href.rstrip("/").split("/")[-1]
                if href in seen:
                    continue
                label = _core._clean(anchor.get_text(" ", strip=True))
                num_match = re.search(r"(\d+(?:\.\d+)?)", label)
                num = num_match.group(1) if num_match else ep_id
                seen.add(href)
                episodes.append({"num": num, "title": label or f"Episode {num}", "url": href})
    if not episodes and watch:
        watch_url = urljoin(BASE + "/", watch.get("href") or "")
        episodes = [{"num": "1", "title": title, "url": watch_url}]
    if not episodes:
        return None
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"hianime_io:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=WATCH_BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for iframe in soup.select("iframe[src]"):
        src = (iframe.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http") and not _core._url_is_junk(src):
            found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:16]


site = _core.Site(
    key="hianime_io", name=_SOURCE, adult=False, search=search, series=series,
    sources=sources, prefix="hianime_io", base_url=BASE,
)
