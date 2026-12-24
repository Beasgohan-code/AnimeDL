"""Synchronous catalog route for the existing worker-thread downloader."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import unquote

from . import catalog


def series_id(value: str) -> str | None:
    if not isinstance(value, str) or not value.startswith("catalog://"):
        return None
    raw = value[len("catalog://"):].strip("/")
    parsed = catalog.parse_catalog_url(value)
    if parsed:
        return parsed[0]
    return unquote(raw) or None


class CatalogRoute:
    def __init__(self, progress_queue=None, allow_adult=None):
        self.progress_queue = progress_queue
        self.allow_adult = allow_adult
        self._series_cache = {}

    def _put(self, payload: dict) -> None:
        if self.progress_queue is not None:
            try:
                self.progress_queue.put(payload)
            except Exception:
                pass

    def _episodes(self, sid: str) -> tuple[dict, list[dict]]:
        info = asyncio.run(catalog.series(sid, allow_adult=self.allow_adult)) or {}
        self._series_cache[sid] = info
        cover = info.get("cover") or info.get("image") or ""
        episodes = []
        for index, row in enumerate(info.get("episodes") or [], 1):
            number = str(row.get("num") or index)
            episodes.append({
                **row,
                "title": row.get("title") or f"Episode {number}",
                "url": catalog.catalog_url(sid, number),
                "ep_number": number,
                "ep_id": number,
                "series_title": info.get("title") or sid,
                "thumbnail": row.get("thumbnail") or cover,
            })
        return info, episodes

    def list_episodes(self, value):
        sid = series_id(value)
        if not sid:
            raise ValueError("not a catalog series URL")
        _info, episodes = self._episodes(sid)
        return episodes

    def download_episode(self, url, quality="auto", name_override=None,
                         season_override=None, ep_num_override=None):
        parsed = catalog.parse_catalog_url(url)
        if not parsed:
            raise ValueError("not a catalog episode URL")
        sid, episode = parsed
        title = name_override or f"{sid} - Episode {episode}"
        info = self._series_cache.get(sid) or (
            asyncio.run(catalog.series(sid, allow_adult=self.allow_adult)) or {}
        )
        self._series_cache[sid] = info
        cover = info.get("cover") or info.get("image") or ""
        self._put({"status": f"Preparing {title}"})

        def progress(payload):
            if "finished" in payload:
                return
            item = dict(payload)
            item.setdefault("title", title)
            self._put(item)

        try:
            path = Path(asyncio.run(catalog.download_episode(
                sid, episode, quality=quality, title=title, progress=progress,
                allow_adult=self.allow_adult,
            )))
            if name_override:
                safe = re.sub(r'[\\/*?:"<>|]', "", name_override).strip() or path.stem
                renamed = path.with_name(safe + path.suffix)
                if renamed != path:
                    path.replace(renamed)
                    path = renamed
            self._put({
                "finished": True, "filename": str(path), "title": title,
                "thumbnail": cover, "cover": cover,
            })
            return str(path)
        except Exception as exc:
            self._put({"error": str(exc), "title": title})
            return False

    def download_all_episodes(self, url, quality="auto"):
        produced = False
        for episode in self.list_episodes(url):
            produced = bool(self.download_episode(
                episode["url"], quality=quality)) or produced
        return produced

    def download_range(self, url, start, end, quality="auto"):
        produced = False
        for episode in self.list_episodes(url):
            try:
                number = int(float(episode.get("ep_number") or 0))
            except (TypeError, ValueError):
                continue
            if start <= number <= end:
                produced = bool(self.download_episode(
                    episode["url"], quality=quality)) or produced
        return produced

    def get_episode_info(self, url):
        parsed = catalog.parse_catalog_url(url)
        if not parsed:
            return {}
        sid, episode = parsed
        return {"sid": sid, "episode": episode, "url": url}

    def get_anime_info(self, value):
        sid = series_id(value)
        return asyncio.run(catalog.series(sid, allow_adult=self.allow_adult)) if sid else {}

    def search_anime(self, query, limit=24):
        rows = asyncio.run(catalog.search_all(query, allow_adult=self.allow_adult))
        return [{
            "title": row["title"], "id": row["id"],
            "type": row.get("type") or "ANIME",
            "url": row.get("url") or "", "source": row.get("source", ""),
            "cover": row.get("cover") or row.get("poster") or row.get("image") or "",
            "catalog": row.get("catalog", True),
            "provider": row.get("provider", ""),
            "adult": bool(row.get("adult")),
        } for row in rows[:limit]]
