"""DonghuaFun (donghuafun.com) donghua adapter.

DonghuaFun is a MacCMS site.  Search uses ``/index.php/vod/search.html?wd=``;
series pages list play links ``/index.php/vod/play/id/<id>/sid/<s>/nid/<n>.html``
labelled ``EP<n>``.  Play pages embed a ``player_aaaa`` JSON object whose
``from``/``url`` pair identifies the host (for Dailymotion the value is the
video id).
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://donghuafun.com"
_SOURCE = "DonghuaFun"
_PLAYER_RX = re.compile(r"var\s+player_aaaa\s*=\s*(\{.*?\})\s*;?\s*</script>", re.S)
_PLAY_ID_RX = re.compile(r"/vod/play/id/(\d+)/sid/(\d+)/nid/(\d+)\.html")
_EP_LABEL_RX = re.compile(r"(?:EP|Episode)\s*(\d+(?:\.\d+)?)", re.I)


def search(query: str):
    response = _core._get(BASE + "/index.php/vod/search.html", base=BASE + "/",
                          params={"wd": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select('a[href*="/index.php/vod/detail/id/"]'):
        href = urljoin(BASE + "/", link.get("href") or "")
        if href in seen:
            continue
        title = _core._clean(link.get("title")) or _core._clean(link.get_text(" ", strip=True))
        if not title or len(title) < 2:
            img = link.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
        if not title or len(title) < 2:
            continue
        img = link.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("data-original") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"donghuafun:{href}", "title": title, "url": href, "cover": cover,
            "source": _SOURCE, "type": "DONGHUA",
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1, .detail-title")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    episodes, seen = [], set()
    for anchor in soup.select('a[href*="/vod/play/id/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        match = _PLAY_ID_RX.search(href)
        if not match:
            continue
        label = _core._clean(anchor.get_text(" ", strip=True))
        ep_match = _EP_LABEL_RX.search(label)
        num = ep_match.group(1) if ep_match else match.group(3)
        if num in seen:
            continue
        seen.add(num)
        episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        episodes = [{"num": "1", "title": title, "url": url}]
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"donghuafun:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    found = []
    match = _PLAYER_RX.search(response.text)
    if match:
        try:
            player = json.loads(match.group(1))
        except ValueError:
            player = {}
        src = str(player.get("url") or "").strip()
        host = str(player.get("from") or "").strip().lower()
        if src:
            if src.startswith("http"):
                found.append(src)
            elif host == "dailymotion":
                found.append(f"https://www.dailymotion.com/embed/video/{src}")
            elif host in {"youtube", "yt"}:
                found.append(f"https://www.youtube.com/embed/{src}")
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="donghuafun", name=_SOURCE, adult=False, search=search, series=series,
    sources=sources, prefix="donghuafun", base_url=BASE,
)
