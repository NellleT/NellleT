"""Загрузка Shorts через официальный YouTube Data API, с докачкой при обрыве."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import httpx

from ..oauth import Accounts
from . import PublishError, Sent, why

UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024  # должно делиться на 256 КБ


class YouTubeRoute:
    def __init__(self, accounts: Accounts, http: httpx.Client | None = None, pause: float = 2):
        self.accounts = accounts
        self.http = http or httpx.Client(timeout=120)
        self.pause = pause

    def send(
        self, path: Path, caption: dict, *, paid: bool, progress: Callable[[float], None] = lambda _: None
    ) -> Sent:
        size = path.stat().st_size
        auth = {"Authorization": f"Bearer {self.accounts.token('youtube')}"}
        opened = self.http.post(
            UPLOAD,
            params={"uploadType": "resumable", "part": "snippet,status,paidProductPlacementDetails"},
            headers={**auth, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
            json={
                "snippet": {
                    "title": caption["title"],
                    "description": caption["text"],
                    "tags": caption["tags"],
                    "categoryId": "20",
                    "defaultLanguage": "ru",
                },
                "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
                # YouTube просит отмечать любую платную интеграцию, Shorts тоже.
                "paidProductPlacementDetails": {"hasPaidProductPlacement": paid},
            },
        )
        if opened.is_error or "location" not in opened.headers:
            raise PublishError(f"YouTube не начал загрузку: {why(opened)}", retry=opened.status_code >= 500)
        video = self._upload(opened.headers["location"], path, size, progress)
        return Sent("live", video["id"], f"https://www.youtube.com/shorts/{video['id']}")

    def _upload(self, url: str, path: Path, size: int, progress: Callable[[float], None]) -> dict:
        at, fails = 0, 0
        with path.open("rb") as fh:
            while True:
                fh.seek(at)
                data = fh.read(CHUNK)
                try:
                    reply = self.http.put(
                        url, content=data, headers={"Content-Range": f"bytes {at}-{at + len(data) - 1}/{size}"}
                    )
                except httpx.TransportError:
                    reply = None
                if reply is not None and reply.status_code in (200, 201):
                    progress(1)
                    return reply.json()
                if reply is not None and reply.status_code == 308:
                    at, fails = _next(reply, at), 0
                    progress(at / size)
                    continue
                if reply is not None and reply.status_code < 500:
                    raise PublishError(f"YouTube прервал загрузку: {why(reply)}")
                fails += 1
                if fails > 5:
                    raise PublishError("YouTube не отвечает", retry=True)
                time.sleep(self.pause * 2 ** (fails - 1))
                asked = self.http.put(url, headers={"Content-Range": f"bytes */{size}"})
                if asked.status_code in (200, 201):
                    return asked.json()
                if asked.status_code == 308:
                    at = _next(asked, 0)


def _next(reply: httpx.Response, fallback: int) -> int:
    """Сервер сам говорит, сколько байт у него есть. Нет заголовка - нет ни одного."""
    got = reply.headers.get("range")
    return int(got.rsplit("-", 1)[1]) + 1 if got else fallback
