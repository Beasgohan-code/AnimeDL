"""Hentaisea (hentaisea.com) adult video adapter.

Hentaisea renders a flat video catalogue with a server-side search
(``/search?q=``).  Each watch page exposes the direct MP4 through
``.player[data-src]`` (e.g. ``/stream/5947.mp4``) and a schema.org
``contentUrl``; sibling episodes are linked with ``a.btn--ghost``.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaisea.com"
_SOURCE = "Hentaisea"


def search(query: str):
    response = _core._get(BASE + "/search", base=BASE + "/", params={"q": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select('a[href^="/video/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        title = _core._clean(anchor.get_text(" ", strip=True))
        if not title or re.fullmatch(r"[\d:]+(?:\s*HD)?", title):
            # Duration-only thumbnail link: use its title/aria-label or slug.
            title = _core._clean(anchor.get("title") or anchor.get("aria-label"))
        if not title:
            slug = href.rstrip("/").split("/")[-1]
            title = slug.replace("-", " ").title()
        if len(title) < 2:
            continue
        img = anchor.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"hentaisea:{href}",
            "title": title,
            "url": href,
            "cover": cover,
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
    node = soup.select_one("h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1].replace("-", " ").title()
    og = soup.select_one('meta[property="og:image"]')
    cover = og.get("content", "") if og else ""
    episodes, seen = [], set()
    for anchor in soup.select('a.btn--ghost[href^="/video/"], .episodes a[href^="/video/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        label = _core._clean(anchor.get_text())
        match = re.search(r"(\d+(?:\.\d+)?)", label)
        num = match.group(1) if match else str(len(episodes) + 1)
        if num in {row["num"] for row in episodes}:
            continue
        seen.add(href)
        episodes.append({"num": num, "title": label or f"Episode {num}", "url": href})
    if url.rstrip("/") not in seen:
        match = re.search(r"(\d+(?:\.\d+)?)", title)
        num = match.group(1) if match else "1"
        if num in {row["num"] for row in episodes}:
            num = str(len(episodes) + 1)
        episodes.append({"num": num, "title": title, "url": url})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    info = {"id": f"hentaisea:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    found = []
    player = soup.select_one(".player[data-src]")
    if player:
        src = player.get("data-src") or ""
        if src.startswith("/"):
            src = urljoin(BASE + "/", src)
        if src.startswith("http"):
            found.append(src)
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "{}")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("contentUrl"):
            found.append(str(data["contentUrl"]))
    found.extend(_core._streams_from_html(response.text, ep_url))
    found = [u for u in found if "blank.mp4" not in u and "/assets/vendor/" not in u]
    return list(dict.fromkeys(found))[:8]


site = _core.Site(
    key="hentaisea",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hentaisea",
    base_url=BASE,
)
