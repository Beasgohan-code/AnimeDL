"""AnimeKaizoku anime source adapter (animekaizoku.xyz).

The site is a WordPress "Jannah" magazine with one post per anime.  Search
results live in ``.post-item`` cards and each post exposes its download table
(``table[id^=glist-ddl]``) with quality headers, host columns and
``/redirect/?id=...`` links.  This adapter parses those tables directly and
resolves the redirect chain to the real file-host URL.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from .. import anime_sites as _core

BASE = "https://animekaizoku.xyz"
_SOURCE = "AnimeKaizoku"


def _cover_from(img) -> str:
    if not img:
        return ""
    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        value = (img.get(attr) or "").strip()
        if value and not value.startswith("data:"):
            return urljoin(BASE + "/", value)
    return ""


def search(query: str):
    response = _core._get(BASE + "/", base=BASE + "/", params={"s": query}, timeout=14)
    if not response or response.status_code != 200:
        return []
    soup = _core._soup(response.text)
    rows, seen = [], set()
    for card in soup.select("li.post-item, article.post-item, .post-item, .post-item-inner"):
        link = (card.select_one("h2.post-title a[href]")
                or card.select_one(".post-title a[href]")
                or card.select_one("a.post-thumb[href]"))
        if not link:
            continue
        href = urljoin(BASE + "/", link.get("href") or "")
        if not href.startswith("http") or href in seen:
            continue
        title = _core._clean(link.get_text()) or _core._clean(link.get("aria-label"))
        if not title or len(title) < 2:
            continue
        seen.add(href)
        cover = _cover_from(card.select_one(".post-thumb img, img"))
        rows.append({
            "id": f"animekaizoku:{href}",
            "title": title,
            "url": href,
            "cover": cover,
            "source": _SOURCE,
            "type": "ANIME",
        })
        if len(rows) >= 20:
            break
    return rows


def _download_tables(soup):
    tables = []
    for table in soup.select("table[id^=glist-ddl], table.glist, .entry-content table"):
        header = " ".join(th.get_text(" ", strip=True) for th in table.select("th"))
        if "download" in header.lower() or table.select("td.downloadbutton"):
            tables.append(table)
    return tables


def series(url: str):
    response = _core._get(url, base=BASE + "/", timeout=15)
    if not response or response.status_code != 200:
        return None
    soup = _core._soup(response.text)
    node = soup.select_one("h1.entry-title, h1.post-title, h1")
    title = _core._clean(node.get_text()) if node else url.rstrip("/").split("/")[-1].replace("-", " ").title()
    meta = _core._page_meta(soup)
    cover = meta.get("cover", "")
    episodes, seen = [], set()
    index = 0
    for table in _download_tables(soup):
        hosts = [th.get_text(" ", strip=True) for th in table.select("th")]
        host = hosts[1] if len(hosts) > 1 else "Download"
        quality = ""
        for tr in table.select("tr"):
            quality_cell = tr.select_one("td.ziptitle a, td.ziptitle")
            if quality_cell:
                quality = _core._clean(quality_cell.get_text()) or quality
                continue
            link = tr.select_one("td.downloadbutton a.ddl-link[href], td.downloadbutton a[href]")
            if not link:
                continue
            href = urljoin(BASE + "/", link.get("href") or "")
            if href in seen:
                continue
            seen.add(href)
            label = _core._clean(link.get_text()) or "Download"
            cells = tr.select("td")
            size = ""
            if len(cells) > 1 and not "downloadbutton" in (cells[-1].get("class") or []):
                size = _core._clean(cells[-1].get_text())
            row_quality = quality or (label if re.fullmatch(r"(?:\d{3,4}p|4k|fhd|hd)", label, re.I) else "")
            index += 1
            title_bits = [bit for bit in (row_quality, label if label != row_quality else "", host, size) if bit]
            episodes.append({
                "num": str(index),
                "title": " · ".join(title_bits)[:90] or f"Download {index}",
                "url": href,
                "quality": row_quality,
                "host": host,
                "size": size,
            })
    if not episodes:
        # Some posts are single-page download buttons outside a table.
        for link in soup.select("a.ddl-link[href], a.downloadbutton[href], .entry-content a[href*='/redirect/']"):
            href = urljoin(BASE + "/", link.get("href") or "")
            if href in seen:
                continue
            seen.add(href)
            index += 1
            episodes.append({"num": str(index), "title": _core._clean(link.get_text()) or f"Download {index}", "url": href})
    if not episodes:
        return None
    info = {"id": f"animekaizoku:{url}", "title": title, "cover": cover, "episodes": episodes}
    info.update({k: v for k, v in meta.items() if k != "cover"})
    return info


_META_REFRESH = re.compile(r'content=["\']\d+;\s*url=([^"\']+)', re.I)


def sources(ep_url: str, hash_: str = ""):
    response = _core._get(ep_url, base=BASE + "/", timeout=15)
    if not response:
        return []
    found = _core._streams_from_html(response.text, response.url or ep_url)
    final_url = str(getattr(response, "url", "") or "")
    if final_url and final_url != ep_url and "animekaizoku.xyz" not in final_url:
        # A resolved file-host / shortener page is still a real destination;
        # prefer a direct media URL when the shortener exposes one.
        if not found:
            match = _META_REFRESH.search(response.text or "")
            if match:
                target = urljoin(final_url, match.group(1).strip())
                if target.startswith("http"):
                    return [target]
            found = [final_url]
    return found[:12]


site = _core.Site(
    key="animekaizoku",
    name=_SOURCE,
    adult=False,
    search=search,
    series=series,
    sources=sources,
    prefix="animekaizoku",
    base_url=BASE,
)
