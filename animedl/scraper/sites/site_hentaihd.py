"""HentaiHD (hentaihd.net) adult adapter (key ``hhd``).

HentaiHD is WordPress with custom ``anime`` / ``episode`` post types.
Search uses the public WP REST search endpoint
(``/wp-json/wp/v2/search?subtype=anime``).  Series pages list episodes in
``.ah-playlist-link`` rows.  Episode pages use a custom media player whose
stream is resolved by POSTing the episode's ESV ULID to
``/wp-json/animehub/v1/video-url`` with the page's REST nonce.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://hentaihd.net"
_SOURCE = "HentaiHD"
_EP_RX = re.compile(r"episode[- ]?(\d+(?:\.\d+)?)", re.I)


def search(query: str):
    response = _core._get(
        BASE + "/wp-json/wp/v2/search", base=BASE + "/", timeout=14,
        params={"search": query, "subtype": "anime", "per_page": 20},
        headers={"Accept": "application/json"},
    )
    rows, seen = [], set()
    if response and response.status_code == 200:
        try:
            data = response.json()
        except ValueError:
            data = []
        for item in data or []:
            if not isinstance(item, dict):
                continue
            href = str(item.get("url") or "")
            title = _core._clean(re.sub(r"<[^>]+>", "", str(item.get("title") or "")))
            if not href.startswith("http") or not title or href in seen:
                continue
            seen.add(href)
            rows.append({
                "id": f"hhd:{href}",
                "title": title,
                "url": href,
                "cover": "",
                "source": _SOURCE,
                "type": "HENTAI",
                "adult": True,
            })
    if rows:
        return rows[:20]
    # Fallback: HTML search redirects to /search/<q>/.
    html = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not html or html.status_code != 200:
        return []
    soup = _core._soup(html.text)
    for anchor in soup.select(".anime-card__link[href*='/anime/']"):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        title_node = anchor.select_one(".anime-card__title, h3, h2")
        title = _core._clean(title_node.get_text()) if title_node else _core._clean(anchor.get("title"))
        if not title:
            continue
        img = anchor.select_one("img")
        cover = (img.get("src") or img.get("data-src") or "") if img else ""
        seen.add(href)
        rows.append({
            "id": f"hhd:{href}", "title": title, "url": href, "cover": cover,
            "source": _SOURCE, "type": "HENTAI", "adult": True,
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
    title = _core._clean(node.get_text()) if node else ""
    if not title:
        og = soup.select_one('meta[property="og:title"]')
        title = _core._clean(og.get("content")) if og else url.rstrip("/").split("/")[-1]
    og_img = soup.select_one('meta[property="og:image"]')
    cover = og_img.get("content", "") if og_img else ""
    episodes, seen = [], set()
    for anchor in soup.select("a.ah-playlist-link[href*='/episode/'], a[href*='/episode/']"):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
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
        return None
    info = {"id": f"hhd:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update(_core._page_meta(soup))
    return info


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return []
    text = response.text
    found = []
    nonce_match = re.search(r'"restNonce"\s*:\s*"([^"]+)"', text)
    nonce = nonce_match.group(1) if nonce_match else ""
    ulid_match = re.search(r'data-esv-ulid="([^"]+)"', text)
    if ulid_match:
        payload = {"id": ulid_match.group(1), "type": "esv", "nonce": nonce}
        api = _core._post(
            BASE + "/wp-json/animehub/v1/video-url", base=ep_url, timeout=14,
            json=payload, headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        if api and api.status_code == 200:
            try:
                data = api.json()
            except ValueError:
                data = {}
            if isinstance(data, dict) and data.get("url"):
                found.append(str(data["url"]))
    soup = _core._soup(text)
    for iframe in soup.select("iframe[src]"):
        src = iframe.get("src") or ""
        if src.startswith("http"):
            found.append(src)
    found.extend(_core._streams_from_html(text, ep_url))
    return list(dict.fromkeys(found))[:10]


site = _core.Site(
    key="hhd",
    name=_SOURCE,
    adult=True,
    search=search,
    series=series,
    sources=sources,
    prefix="hhd",
    base_url=BASE,
)
