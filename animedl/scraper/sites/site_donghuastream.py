"""DonghuaStream (donghuastream.org) donghua adapter.

DonghuaStream is a WordPress "animestream" donghua site.  This adapter parses
its search grid (``.listupd .bsx a.tip[title]``), collects episode posts from
``-episode-<n>`` slugs, and extracts player URLs from the base64 option
payloads of the episode page.  Unlike plain iframe extraction it also reads
schema.org ``embedUrl`` meta tags embedded in the decoded player markup.
"""
from __future__ import annotations

import base64
import html as _html
import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://donghuastream.org"
_SOURCE = "DonghuaStream"
_EP_RX = re.compile(r"episode[- ]?(\d+(?:\.\d+)?)", re.I)
_SRC_RX = re.compile(r'(?:src|data-src)=["\']([^"\']+)["\']', re.I)
_EMBED_META_RX = re.compile(r'embedUrl["\']?\s+content=["\']([^"\']+)["\']', re.I)


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for link in soup.select(".listupd .bsx a.tip[href], .listupd .bsx a[href]"):
        href = urljoin(BASE + "/", link.get("href") or "")
        if "/anime/" not in href or href in seen:
            continue
        title = _core._clean(link.get("title"))
        if not title:
            node = link.select_one(".tt, .title")
            title = _core._clean(node.get_text()) if node else ""
        if not title or len(title) < 2:
            continue
        img = link.select_one("img")
        cover = ""
        if img:
            cover = img.get("data-src") or img.get("data-lazy-src") or img.get("src") or ""
            if cover and not cover.startswith("http"):
                cover = urljoin(BASE + "/", cover)
        seen.add(href)
        rows.append({
            "id": f"donghuastream:{href}",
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
    node = soup.select_one("h1.entry-title, h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1]
    episodes, seen = [], set()
    for anchor in soup.select('a[href*="episode"]'):
        href = urljoin(BASE + "/", anchor.get("href") or "")
        if href in seen:
            continue
        match = _EP_RX.search(href) or _EP_RX.search(anchor.get_text(" ", strip=True))
        if not match:
            continue
        num = match.group(1)
        if num in {row["num"] for row in episodes}:
            continue
        seen.add(href)
        episodes.append({"num": num, "title": f"Episode {num}", "url": href})
    episodes.sort(key=lambda row: float(row["num"]) if row["num"].replace(".", "", 1).isdigit() else 0)
    if not episodes:
        if soup.select("select option[value], iframe[src]"):
            episodes = [{"num": "1", "title": title, "url": url}]
        else:
            return None
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    info = {"id": f"donghuastream:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


def _decode_option(value: str) -> str:
    try:
        padded = value + "=" * (-len(value) % 4)
        return base64.b64decode(padded).decode("utf-8", "ignore")
    except Exception:
        return ""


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
        decoded = _html.unescape(_decode_option(raw))
        if not decoded:
            continue
        for match in _EMBED_META_RX.finditer(decoded):
            found.append(match.group(1))
        for match in _SRC_RX.finditer(decoded):
            src = match.group(1)
            if src.startswith("//"):
                src = "https:" + src
            if src.startswith("http") and not src.startswith("about:"):
                found.append(src)
    found.extend(_core._streams_from_html(response.text, ep_url))
    found = [u for u in found if not u.startswith("about:")]
    return list(dict.fromkeys(found))[:16]


site = _core.Site(
    key="donghuastream",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="donghuastream",
    base_url=BASE,
)
