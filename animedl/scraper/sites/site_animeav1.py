"""AnimeAV1 (animeav1.com) Spanish anime adapter.

AnimeAV1 is a SvelteKit app.  Its catalog search is a plain GET
``/catalogo?search=``.  Series pages embed the episode list inside the
SvelteKit hydration payload as ``episodes:[{id,number},...]`` and episode
pages expose ``embeds:{SUB:[{server,url},...],DUB:[...]}`` plus a fallback
``<iframe>``.
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus, urljoin

from .. import anime_sites as _core

BASE = "https://animeav1.com"
_SOURCE = "AnimeAV1"
_EPISODES_RX = re.compile(r"episodes:\[(.*?)\]", re.S)
_NUMBER_RX = re.compile(r"number:(\d+(?:\.\d+)?)")
_EMBED_BLOCK_RX = re.compile(r"embeds:\{(.*?)\}\s*,\s*downloads:", re.S)
_URL_RX = re.compile(r'url:"(https?://[^"]+)"')


def search(query: str):
    response = _core._get(BASE + "/catalogo", base=BASE + "/", params={"search": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for anchor in soup.select('a[href^="/media/"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        label = _core._clean(anchor.get_text())
        if label.lower().startswith("ver "):
            label = label[4:]
        card = anchor.find_parent(["article", "div"])
        title = label
        if card:
            heading = card.select_one("h3, h2, .text-lead")
            if heading:
                title = _core._clean(heading.get_text())
        if not title or len(title) < 2 or href in seen:
            continue
        if "/media/" not in href or href.rstrip("/").count("/") > 4:
            # Episode links have /media/<slug>/<number>; keep only series cards.
            continue
        seen.add(href)
        cover = ""
        if card:
            img = card.select_one("img")
            if img:
                cover = img.get("src") or img.get("data-src") or ""
                if cover and not cover.startswith("http"):
                    cover = urljoin(BASE + "/", cover)
        rows.append({
            "id": f"animeav1:{href}",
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
    text = response.text
    soup = _core._soup(text)
    node = soup.select_one("h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    slug = url.rstrip("/").split("/")[-1]
    episodes = []
    block = _EPISODES_RX.search(text)
    if block:
        for match in _NUMBER_RX.finditer(block.group(1)):
            number = match.group(1)
            episodes.append({
                "num": number,
                "title": f"Episodio {number}",
                "url": f"{BASE}/media/{slug}/{number}",
            })
    if not episodes:
        for anchor in soup.select(f'a[href^="/media/{slug}/"]'):
            href = urljoin(BASE + "/", anchor.get("href") or "")
            number = href.rstrip("/").split("/")[-1]
            if number.replace(".", "", 1).isdigit():
                episodes.append({"num": number, "title": f"Episodio {number}", "url": href})
    if not episodes:
        return None
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    if not cover:
        og = soup.select_one('meta[property="og:image"], meta[name="twitter:image"]')
        cover = og.get("content", "") if og else ""
    info = {"id": f"animeav1:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    text = response.text
    found = []
    block = _EMBED_BLOCK_RX.search(text)
    if block:
        found.extend(_URL_RX.findall(block.group(1)))
    soup = _core._soup(text)
    for iframe in soup.select("iframe[src]"):
        src = iframe.get("src") or ""
        if src.startswith("http"):
            found.append(src)
    found.extend(_core._streams_from_html(text, ep_url))
    return list(dict.fromkeys(found))[:12]


site = _core.Site(
    key="animeav1",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="animeav1",
    base_url=BASE,
)
