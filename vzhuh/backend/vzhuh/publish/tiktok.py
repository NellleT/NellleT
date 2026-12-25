"""Черновик в приложение TikTok.

Полный автопостинг в свои аккаунты TikTok сторонним утилитам не одобряет
(https://developers.tiktok.com/docs/en/content-sharing-guidelines), поэтому здесь
официальный путь «отправить в приложение»: ролик приходит уведомлением, а подпись,
пометку о рекламе и кнопку «Опубликовать» человек ставит сам.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import httpx

from ..oauth import Accounts
from . import PublishError, Sent, why

API = "https://open.tiktokapis.com/v2/post/publish"
WHOLE = 64 * 1024 * 1024  # до этого размера файл уходит одним куском
CHUNK = 32 * 1024 * 1024


class TikTokRoute:
    def __init__(self, accounts: Accounts, http: httpx.Client | None = None, pause: float = 3):
        self.accounts = accounts
        self.http = http or httpx.Client(timeout=180)
        self.pause = pause

    def send(
        self, path: Path, caption: dict, *, paid: bool, progress: Callable[[float], None] = lambda _: None
    ) -> Sent:
        size = path.stat().st_size
        chunk = size if size <= WHOLE else CHUNK
        total = max(size // chunk, 1)
        auth = {"Authorization": f"Bearer {self.accounts.token('tiktok')}"}
        data = self._call(
            "inbox/video/init/",
            auth,
            {
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": size,
                    "chunk_size": chunk,
                    "total_chunk_count": total,
                }
            },
        )
        with path.open("rb") as fh:
            for i in range(total):
                first = i * chunk
                last = size - 1 if i == total - 1 else first + chunk - 1
                reply = self.http.put(
                    data["upload_url"],
                    content=fh.read(last - first + 1),
                    headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {first}-{last}/{size}"},
                )
                if reply.is_error:
                    raise PublishError(f"TikTok не принял файл: {why(reply)}", retry=reply.status_code >= 500)
                progress((last + 1) / size)
        self._delivered(auth, data["publish_id"])
        return Sent(
            "draft",
            data["publish_id"],
            note="Открой уведомление в TikTok, вставь подпись, включи пометку о рекламе и опубликуй",
        )

    def _delivered(self, auth: dict, publish_id: str) -> None:
        for _ in range(20):
            state = self._call("status/fetch/", auth, {"publish_id": publish_id})
            if state.get("status") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
                return
            if state.get("status") == "FAILED":
                raise PublishError(f"TikTok отклонил ролик: {state.get('fail_reason', 'без объяснений')}")
            time.sleep(self.pause)
        # Файл принят, просто TikTok ещё обрабатывает его: это не ошибка.

    def _call(self, path: str, auth: dict, body: dict) -> dict:
        reply = self.http.post(f"{API}/{path}", headers=auth, json=body)
        if reply.is_error:
            raise PublishError(f"TikTok ответил {why(reply)}", retry=reply.status_code >= 500)
        return reply.json().get("data", {})
