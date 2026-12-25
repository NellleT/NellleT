"""Upload-Post: сторонний сервис с одобренным доступом к TikTok. https://docs.upload-post.com/api/reference

Ролик уходит на чужой сервер, поэтому маршрут включается только своим ключом.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from ..config import Config
from . import PublishError, Sent, why

URL = "https://api.upload-post.com/api/upload"


class UploadPostRoute:
    def __init__(self, config: Config, platform: str, http: httpx.Client | None = None):
        self.config = config
        self.platform = platform
        self.http = http or httpx.Client(timeout=300)

    def send(
        self, path: Path, caption: dict, *, paid: bool, progress: Callable[[float], None] = lambda _: None
    ) -> Sent:
        if not self.config.uploadpost_key or not self.config.uploadpost_user:
            raise PublishError("Впиши UPLOADPOST_API_KEY и UPLOADPOST_USER в .env")
        title = caption["title"] if self.platform == "youtube" else caption["text"]
        with path.open("rb") as fh:
            reply = self.http.post(
                URL,
                headers={"Authorization": f"Apikey {self.config.uploadpost_key}"},
                data={
                    "user": self.config.uploadpost_user,
                    "platform[]": self.platform,
                    "title": title,
                    "description": caption["text"],
                },
                files={"video": (path.name, fh, "video/mp4")},
            )
        if reply.is_error:
            raise PublishError(f"Upload-Post ответил {why(reply)}", retry=reply.status_code >= 500)
        body = reply.json()
        result = (body.get("results") or {}).get(self.platform) or {}
        if body.get("success") is False or result.get("success") is False:
            raise PublishError(f"Upload-Post не выложил ролик: {result.get('error') or body.get('message')}")
        progress(1)
        link = result.get("url") or result.get("post_url") or ""
        return Sent("live", str(result.get("post_id") or body.get("request_id") or ""), link)
