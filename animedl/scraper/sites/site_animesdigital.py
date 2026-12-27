"""AnimesDigital (animesdigital.org) Portuguese anime adapter.

Search redirects ``/pesquisa/?s=<q>`` to ``/pesquisa/<q>/``.  Series pages
list episodes as ``a[href*="/video/a/"]`` rows.  Episode pages put each
player inside ``#player iframe``; some players are proxied through a
base64-encoded path on the same domain (``/aHR0...``) which this adapter
decodes back to the real embed URL.
"""
from __future__ import annotations

import base64
import re
from urllib.parse import quote, urljoin, urlsplit

from .. import anime_sites as _core

BASE = "https://animesdigital.org"
_SOURCE = "AnimesDigital"
_EP_RX = re.compile(r"Epis[oó]dio\s*(\d+(?:\.\d+)?)", re.I)


def search(query: str):
    response = _core._get(BASE + "/pesquisa/" + quote(query, safe="") + "/", base=BASE + "/", timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select('a[href*="/anime/a/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        img = anchor.select_one("img")
        title = ""
        if img:
            title = _core._clean(img.get("alt"))
            title = re.sub(r"^Assistir\s+|^Ver\s+", "", title, flags=re.I)
            title = re.sub(r"\s+Online em HD$", "", title, flags=re.I)
        if not title:
            title = _core._clean(anchor.get("title"))
            title = re.sub(r"^Assistir\s+|\s+Online em HD$", "", title, flags=re.I)
        if not title or len(title) < 2:
            continue
        cover = ""
        if img:
            cover = img.get("src") or img.get("data-src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"animesdigital:{href}",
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
    episodes, seen = [], set()
    for anchor in soup.select('a[href*="/video/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        label = _core._clean(anchor.get_text(" ", strip=True))
        match = _EP_RX.search(label)
        num = match.group(1) if match else str(len(episodes) + 1)
        if num in {row["num"] for row in episodes}:
            continue
        seen.add(href)
        episodes.append({
            "num": num,
            "title": f"Episódio {num}",
            "url": href,
        })
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        return None
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    info = {"id": f"animesdigital:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def _decode_proxy_url(src: str) -> str:
    """Decode ``https://animesdigital.org/<base64-url>/<rest>`` proxies."""
    try:
        parts = urlsplit(src)
        if "animesdigital.org" not in parts.netloc or not parts.path.startswith("/aHR0"):
            return ""
        token = parts.path.lstrip("/").split("/", 1)[0]
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode("utf-8", "ignore")
        return decoded if decoded.startswith("http") else ""
    except Exception:
        return ""


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    for iframe in soup.select("#player iframe[src], .tab-video iframe[src], iframe[src]"):
        src = iframe.get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if not src.startswith("http"):
            continue
        decoded = _decode_proxy_url(src)
        found.append(decoded or src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="animesdigital",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="animesdigital",
    base_url=BASE,
)
