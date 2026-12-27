"""MonosChinos (monoschinos.st) Spanish anime adapter.

The site is a Laravel app.  Series pages expose a ``.caplist[data-ajax]``
endpoint whose ``/ajax/caplist/<id>`` response is JSON with episode URLs.
Episode pages render server buttons carrying base64-encoded embed URLs in
``button.srv[data-player]``.
"""
from __future__ import annotations

import base64
import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://monoschinos.st"
_SOURCE = "MonosChinos"


def _json(response):
    if not response or response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def search(query: str):
    response = _core._get(BASE + "/buscar", base=BASE + "/", params={"q": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for card in soup.select("a.card-wrap[href]"):
        href = urljoin(BASE + "/", card.get("href") or "")
        if "/anime/" not in href or href in seen:
            continue
        img = card.select_one("img[alt]")
        title = _core._clean(img.get("alt")) if img else ""
        if not title:
            title = _core._clean(card.get("aria-label") or card.get("title"))
        if not title or len(title) < 2:
            continue
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"monoschinos:{href}",
            "title": title,
            "url": href,
            "cover": cover,
            "source": _SOURCE,
            "type": "ANIME",
        })
        if len(rows) >= 20:
            break
    return rows


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    cover = ""
    og = soup.select_one('meta[property="og:image"]')
    if og:
        cover = og.get("content") or ""
    holder = soup.select_one(".caplist[data-ajax]")
    ajax_url = holder.get("data-ajax") if holder else ""
    episodes = []
    if ajax_url:
        page = _json(_core._get(ajax_url, base=url, timeout=14,
                                headers={"X-Requested-With": "XMLHttpRequest"}))
        caplist_url = (page or {}).get("paginate_url") or ""
        if caplist_url:
            listing = _json(_core._get(caplist_url, base=url, timeout=14,
                                       headers={"X-Requested-With": "XMLHttpRequest"}))
            for cap in (listing or {}).get("caps") or []:
                if not isinstance(cap, dict) or not cap.get("url"):
                    continue
                num = str(cap.get("episodio") or len(episodes) + 1)
                match = re.search(r"-episodio-(\d+(?:\.\d+)?)", str(cap.get("url") or ""))
                if match:
                    num = match.group(1)
                if num in {row["num"] for row in episodes}:
                    num = f"{num}.{len(episodes) + 1}"
                episodes.append({
                    "num": num,
                    "title": f"Episodio {num}",
                    "url": urljoin(BASE + "/", str(cap["url"])),
                    "thumbnail": str(cap.get("thumb") or ""),
                })
    if not episodes:
        for anchor in soup.select("a[href*='/ver/']"):
            href = urljoin(BASE + "/", anchor.get("href") or "")
            if href not in {row["url"] for row in episodes}:
                episodes.append({"num": str(len(episodes) + 1), "title": _core._clean(anchor.get_text()) or "Episodio", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        return None
    info = {"id": f"monoschinos:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def _decode_player(value: str) -> str:
    try:
        raw = value + "=" * (-len(value) % 4)
        return base64.b64decode(raw).decode("utf-8", "ignore").strip()
    except Exception:
        return ""


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for button in soup.select("button.srv[data-player], [data-player]"):
        decoded = _decode_player(button.get("data-player") or "")
        if decoded.startswith("http") or decoded.startswith("//"):
            found.append("https:" + decoded if decoded.startswith("//") else decoded)
    found.extend(_core._streams_from_html(response.text, ep_url))
    # Deduplicate while keeping server order.
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="monoschinos",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="monoschinos",
    base_url=BASE,
)
