"""Ani.pm / AniPM.pk adapter (re-enabled after domain move).

The site is a React SPA backed by public JSON endpoints:

* ``/api/anime/search?q=`` -> search items with numeric id, poster, synopsis
* ``/api/anime/series/<id>?routes=e4`` -> full series metadata + episodes
* ``/api/anime/playback-bootstrap/settlar/<id>?ep=<n>&lang=sub`` -> selection
* ``/api/anime/settlar/session?selection=...&provider=anipm&ep=...&channel=sub``
  -> ``embedUrl`` for the episode player

The legacy generic module pointed at the retired ``ani.pm`` host; this module
uses the live ``anipm.pk`` API directly.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .. import anime_sites as _core

BASE = "https://anipm.pk"
_SOURCE = "Ani.pm"
_ID_RX = re.compile(r"/anime/(?:[^/]+-)?(\d+)(?:/|$)")
_EP_RX = re.compile(r"/episode-(\d+(?:\.\d+)?)")


def _json(response):
    if not response or response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def search(query: str):
    data = _json(_core._get(BASE + "/api/anime/search", base=BASE + "/",
                            params={"q": query}, timeout=14,
                            headers={"Accept": "application/json"}))
    if not data:
        return []
    rows = []
    for item in (data.get("items") or [])[:20]:
        if not isinstance(item, dict):
            continue
        anime_id = item.get("id")
        title = _core._clean(str(item.get("title") or ""))
        if not anime_id or not title:
            continue
        poster = str(item.get("poster") or "")
        if poster.startswith("/"):
            poster = BASE + poster
        rows.append({
            "id": f"anipm:{anime_id}",
            "title": title,
            "url": f"{BASE}/anime/{anime_id}",
            "cover": poster,
            "source": _SOURCE,
            "type": str(item.get("type") or "ANIME").upper(),
            "year": item.get("year") or "",
            "rating": item.get("score") or "",
            "status": item.get("status") or "",
            "episode_count": item.get("episodeCount") or "",
            "description": _core._clean(str(item.get("synopsis") or ""))[:600],
            "genres": item.get("genres") if isinstance(item.get("genres"), list) else [],
        })
    return rows


def series(url: str):
    match = _ID_RX.search(url)
    if not match:
        return None
    anime_id = match.group(1)
    data = _json(_core._get(f"{BASE}/api/anime/series/{anime_id}", base=BASE + "/",
                            params={"routes": "e4"}, timeout=15,
                            headers={"Accept": "application/json"}))
    if not data:
        return None
    episodes = []
    for row in data.get("episodes") or []:
        if not isinstance(row, dict) or row.get("number") is None:
            continue
        num = str(row.get("number"))
        episodes.append({
            "num": num,
            "title": _core._clean(str(row.get("title") or f"Episode {num}")),
            "url": f"{BASE}/anime/{anime_id}/episode-{num}",
        })
    if not episodes:
        return None
    poster = str(data.get("poster") or "")
    if poster.startswith("/"):
        poster = BASE + poster
    genres = data.get("genres")
    info = {
        "id": f"anipm:{anime_id}",
        "title": _core._clean(str(data.get("title") or url.rstrip("/").split("/")[-1])),
        "cover": poster,
        "episodes": episodes,
        "description": _core._clean(str(data.get("synopsis") or ""))[:600],
        "year": data.get("year") or "",
        "rating": data.get("score") or "",
        "status": data.get("status") or "",
        "genres": genres if isinstance(genres, list) else [],
        "episode_count": data.get("episodeCount") or len(episodes),
    }
    return info


def sources(ep_url: str, hash_: str = ""):
    id_match = _ID_RX.search(ep_url)
    ep_match = _EP_RX.search(ep_url)
    if not id_match or not ep_match:
        return []
    anime_id, ep_num = id_match.group(1), ep_match.group(1)
    headers = {"Accept": "application/json", "Referer": ep_url}
    found = []
    for lang in ("sub", "dub"):
        boot = _json(_core._get(
            f"{BASE}/api/anime/playback-bootstrap/settlar/{anime_id}",
            base=ep_url, timeout=15, params={"ep": ep_num, "lang": lang}, headers=headers,
        ))
        selection = str((boot or {}).get("settlarSelection") or "")
        if not selection:
            continue
        query = urlencode({"selection": selection, "provider": "anipm",
                           "ep": ep_num, "channel": lang})
        session = _json(_core._get(
            f"{BASE}/api/anime/settlar/session?{query}", base=ep_url,
            timeout=15, headers=headers,
        ))
        embed = str((session or {}).get("embedUrl") or "").strip()
        if embed.startswith("http") and embed not in found:
            found.append(embed)
    return found[:6]


site = _core.Site(
    key="anipm", name=_SOURCE, adult=False, search=search, series=series,
    sources=sources, prefix="anipm", base_url=BASE,
)
