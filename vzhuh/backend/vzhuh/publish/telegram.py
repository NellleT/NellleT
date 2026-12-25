"""Бот в Telegram: присылает ролик с готовой подписью и принимает решение кнопкой."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

import httpx

from ..config import Config
from . import PublishError, Sent, why

log = logging.getLogger(__name__)
LIMIT = 50 * 1024 * 1024  # больше бот отправить не может


class Telegram:
    def __init__(self, config: Config, http: httpx.Client | None = None):
        self.chat = config.telegram_chat
        self.base = f"https://api.telegram.org/bot{config.telegram_token}"
        self.on = bool(config.telegram_token and config.telegram_chat)
        self.http = http or httpx.Client(timeout=120)

    def _call(self, method: str, **kwargs) -> dict:
        try:
            reply = self.http.post(f"{self.base}/{method}", **kwargs)
        except httpx.TransportError as exc:
            # В тексте исключения бывает адрес с токеном, поэтому его не показываем.
            raise PublishError("Нет связи с Telegram", retry=True) from exc
        if reply.is_error:
            raise PublishError(f"Telegram ответил {why(reply)}", retry=reply.status_code >= 500)
        return reply.json().get("result", {})

    def video(self, path: Path, text: str, buttons: list[tuple[str, str]]) -> dict:
        if not self.on:
            raise PublishError("Впиши TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID в .env")
        if path.stat().st_size > LIMIT:
            raise PublishError("Ролик больше 50 МБ, бот такой не отправит")
        import json

        keys = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
        with path.open("rb") as fh:
            return self._call(
                "sendVideo",
                files={"video": (path.name, fh, "video/mp4")},
                data={
                    "chat_id": self.chat,
                    "caption": text[:1024],
                    "supports_streaming": "true",
                    "reply_markup": json.dumps(keys),
                },
            )


class TelegramRoute:
    """Ролик приходит в личку к нужному времени: сохранить и выложить с телефона."""

    def __init__(self, bot: Telegram, post_id: int):
        self.bot = bot
        self.post_id = post_id

    def send(
        self, path: Path, caption: dict, *, paid: bool, progress: Callable[[float], None] = lambda _: None
    ) -> Sent:
        mark = "\n\nВключи пометку о рекламе при публикации" if paid else ""
        got = self.bot.video(path, caption["text"] + mark, [("Выложил", f"done:{self.post_id}")])
        return Sent("draft", str(got.get("message_id", "")), note="Ролик и подпись в Telegram")


class Poller(threading.Thread):
    """Слушает нажатия кнопок. Чужие чаты игнорирует."""

    def __init__(self, bot: Telegram, handle: Callable[[str, int], str]):
        super().__init__(daemon=True, name="telegram")
        self.bot = bot
        self.handle = handle
        self.stop = threading.Event()

    def run(self) -> None:
        offset = 0
        while not self.stop.is_set():
            try:
                rows = self.bot._call(
                    "getUpdates", json={"offset": offset, "timeout": 25, "allowed_updates": ["callback_query"]}
                )
            except PublishError as exc:
                log.warning("telegram: %s", exc)
                self.stop.wait(15)
                continue
            for row in rows or []:
                offset = row["update_id"] + 1
                self.accept(row.get("callback_query") or {})

    def accept(self, query: dict) -> None:
        chat = str(((query.get("message") or {}).get("chat") or {}).get("id", ""))
        action, _, number = str(query.get("data", "")).partition(":")
        if chat != str(self.bot.chat) or not number.isdigit():
            return
        try:
            text = self.handle(action, int(number))
        except Exception as exc:  # решение человека не должно ронять слушателя
            log.exception("telegram: %s", action)
            text = f"Не вышло: {exc}"
        try:
            self.bot._call("answerCallbackQuery", json={"callback_query_id": query["id"], "text": text[:200]})
        except PublishError as exc:
            log.warning("telegram: %s", exc)
