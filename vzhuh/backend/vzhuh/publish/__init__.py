"""Куда уходит готовый ролик. У каждого маршрута один метод send."""

from __future__ import annotations

from dataclasses import dataclass


class PublishError(RuntimeError):
    """Площадка не приняла ролик. retry - есть ли смысл попробовать ещё раз."""

    def __init__(self, text: str, *, retry: bool = False):
        super().__init__(text)
        self.retry = retry


@dataclass(frozen=True)
class Sent:
    """live - ролик опубликован, draft - остался последний шаг руками."""

    status: str
    external_id: str = ""
    url: str = ""
    note: str = ""


#: Маршруты для каждой площадки. Первый - самый прямой.
ROUTES = {
    "youtube": ["youtube", "uploadpost", "telegram", "manual"],
    "tiktok": ["tiktok", "uploadpost", "telegram", "manual"],
}
ROUTE_NAMES = {
    "youtube": "Напрямую в YouTube",
    "tiktok": "Черновиком в приложение TikTok",
    "uploadpost": "Через Upload-Post",
    "telegram": "Себе в Telegram",
    "manual": "Выложу сам",
}


def why(reply) -> str:
    """Короткое объяснение отказа из ответа площадки."""
    try:
        data = reply.json()
    except ValueError:
        return f"{reply.status_code}: {reply.text[:200]}"
    error = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(error, dict):
        error = error.get("message") or error.get("description") or error.get("code") or data
    return f"{reply.status_code}: {str(error)[:300]}"
