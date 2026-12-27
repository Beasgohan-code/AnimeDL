"""Anikoto.cz anime source adapter (anikoto.cz).

Anikoto is a CakePHP streaming site whose watch page loads its episode and
server lists through JSON AJAX endpoints:

* ``GET /ajax/episode/list/<show_id>`` -> HTML list of ``a[data-ids]`` rows
* ``GET /ajax/server/list?servers=<data-ids>`` -> HTML server buttons
* ``GET /ajax/server?get=<link_id>`` -> JSON ``{"result": {"url": ...}}``

This module talks to those endpoints directly instead of scraping the
JavaScript-rendered page.
"""
from __future__ import annotations

import json
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://anikoto.cz"
_SOURCE = "Anikoto.cz"
_XHR = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/javascript, */*"}


def _json(response):
    if not response or response.status_code != 200:
        return None
    try:
        return json.loads(response.text)
    except ValueError:
        return None


def search(query: str):
    response = _core._get(BASE + "/filter", base=BASE + "/", params={"keyword": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for card in soup.select("a.item[href]"):
        href = urljoin(BASE + "/", card.get("href") or "")
        if not href.startswith("http") or href in seen:
            continue
        name = card.select_one(".name, .d-title, .title")
        title = _core._clean(name.get_text()) if name else ""
        if not title:
            img = card.select_one("img[alt]")
            title = _core._clean(img.get("alt")) if img else ""
        if not title or len(title) < 2:
            continue
        img = card.select_one(".poster img, img")
        cover = (img.get("src") or img.get("data-src") or "") if img else ""
        if cover and not cover.startswith("http"):
            cover = urljoin(BASE + "/", cover)
        meta = card.select(".meta .dot")
        kind = _core._clean(meta[1].get_text()) if len(meta) > 1 else "ANIME"
        seen.add(href)
        rows.append({
            "id": f"anikotocz:{href}",
            "title": title,
            "url": href,
            "cover": cover,
            "source": _SOURCE,
            "type": kind or "ANIME",
        })
        if len(rows) >= 20:
            break
    return rows


def _episode_rows(show_id: str, watch_url: str):
    response = _core._get(
        f"{BASE}/ajax/episode/list/{show_id}",
        base=watch_url, timeout=14, headers=_XHR,
    )
    data = _json(response)
    if not data or not data.get("result"):
        return []
    soup = _core._soup(str(data["result"]))
    episodes = []
    for anchor in soup.select("a[data-id]"):
        number = _core._clean(anchor.get("data-num") or anchor.get_text())
        if not number:
            continue
        ids = anchor.get("data-ids") or ""
        episodes.append({
            "num": number,
            "title": f"Episode {number}",
            "url": f"{watch_url.split('?')[0]}?ep={number}",
            "hash": ids,
            "sub": anchor.get("data-sub") == "1",
            "dub": anchor.get("data-dub") == "1",
        })
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    return episodes


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    main = soup.select_one("#watch-main[data-id]")
    show_id = (main.get("data-id") if main else "") or ""
    if not show_id:
        return None
    title_node = soup.select_one(".binfo .info h1, .binfo h1, h1.title")
    title = _core._clean(title_node.get_text()) if title_node else ""
    img = soup.select_one(".binfo .poster img, .poster img")
    cover = (img.get("src") or "") if img else ""
    episodes = _episode_rows(show_id, url)
    if not episodes:
        return None
    synopsis = soup.select_one(".synopsis .content, .synopsis")
    info = {
        "id": f"anikotocz:{url}",
        "title": title or url.rstrip("/").split("/")[-1],
        "cover": cover,
        "episodes": episodes,
        "description": _core._clean(synopsis.get_text())[:600] if synopsis else "",
    }
    meta_text = " ".join(node.get_text(" ", strip=True) for node in soup.select(".binfo .meta > div"))
    if meta_text:
        info["status"] = "Finished" if "Finished" in meta_text else ("Airing" if "Currently Airing" in meta_text or "Airing" in meta_text else "")
    return info


def sources(ep_url: str, hash_: str = ""):
    if not hash_:
        return []
    response = _core._get(
        f"{BASE}/ajax/server/list", base=ep_url, timeout=14,
        params={"servers": hash_}, headers=_XHR,
    )
    data = _json(response)
    if not data or not data.get("result"):
        return []
    soup = _core._soup(str(data["result"]))
    links = []
    for item in soup.select("li[data-link-id]"):
        link_id = item.get("data-link-id")
        if link_id:
            links.append((item.get_text(" ", strip=True), link_id))
    found = []
    for label, link_id in links[:8]:
        server = _json(_core._get(
            f"{BASE}/ajax/server", base=ep_url, timeout=12,
            params={"get": link_id}, headers=_XHR,
        ))
        result = (server or {}).get("result")
        if isinstance(result, dict) and result.get("url"):
            url = str(result["url"])
            if url.startswith("//"):
                url = "https:" + url
            if url.startswith("http"):
                found.append(url)
    return found[:12]


site = _core.Site(
    key="anikotocz",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="anikotocz",
    base_url=BASE,
)
