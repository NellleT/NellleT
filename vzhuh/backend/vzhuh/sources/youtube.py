"""YouTube: русскоязычные эфиры и то, что набирает просмотры. Только открытые данные по ключу."""

from __future__ import annotations

from datetime import datetime

import httpx

from . import SourceError

API = "https://www.googleapis.com/youtube/v3"


class YouTube:
    def __init__(self, key: str, http: httpx.Client | None = None):
        self.key = key
        self.http = http or httpx.Client(timeout=20)

    def _get(self, path: str, **params: str) -> dict:
        reply = self.http.get(f"{API}/{path}", params=params, headers={"X-Goog-Api-Key": self.key})
        if reply.is_error:
            try:
                why = reply.json()["error"]["message"]
            except (ValueError, KeyError):
                why = reply.text[:200]
            raise SourceError(f"YouTube ответил {reply.status_code}: {why}")
        return reply.json()

    def live(self, *, region: str = "RU", limit: int = 50) -> list[dict]:
        """Живые игровые эфиры. Поиск дорогой (100 запросов в сутки), поэтому зовём его раз в полчаса."""
        found = self._get(
            "search",
            part="snippet",
            eventType="live",
            type="video",
            videoCategoryId="20",
            relevanceLanguage="ru",
            regionCode=region,
            order="viewCount",
            maxResults=str(min(limit, 50)),
        )
        ids = [i["id"]["videoId"] for i in found.get("items", [])]
        if not ids:
            return []
        rows = self._get("videos", part="snippet,liveStreamingDetails", id=",".join(ids)).get("items", [])
        out = []
        for row in rows:
            live = row.get("liveStreamingDetails", {})
            snippet = row["snippet"]
            if not str(snippet.get("defaultAudioLanguage", "ru")).startswith("ru"):
                continue
            started = live.get("actualStartTime")
            out.append(
                {
                    "id": snippet["channelId"],
                    "login": snippet["channelId"],
                    "name": snippet["channelTitle"],
                    "title": snippet["title"],
                    "game": "",
                    "viewers": int(live.get("concurrentViewers") or 0),
                    "started_at": int(datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp())
                    if started
                    else None,
                    "video_id": row["id"],
                }
            )
        return out

    def views(self, ids: list[str]) -> dict[str, int]:
        """Просмотры наших же роликов: по ним сайт учится и считает деньги."""
        out: dict[str, int] = {}
        for i in range(0, len(ids), 50):
            rows = self._get("videos", part="statistics", id=",".join(ids[i : i + 50])).get("items", [])
            out |= {r["id"]: int(r.get("statistics", {}).get("viewCount") or 0) for r in rows}
        return out
