"""Ограничения площадок в одном месте.

Правила меняются, поэтому рядом с каждым числом стоит источник. Зоны интерфейса
площадки не публикуют в пикселях для обычных роликов: здесь осторожная оценка.
"""

from __future__ import annotations

from dataclasses import dataclass

WIDTH, HEIGHT = 1080, 1920


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def overlap(self, other: Rect) -> float:
        """Доля этого прямоугольника, закрытая другим."""
        w = min(self.right, other.right) - max(self.x, other.x)
        h = min(self.bottom, other.bottom) - max(self.y, other.y)
        return max(w, 0) * max(h, 0) / (self.w * self.h) if self.w and self.h else 0.0


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    #: Что закрывает интерфейс: сверху, справа, снизу, слева.
    ui: tuple[int, int, int, int]
    title_limit: int
    hashtags: int
    max_seconds: int
    per_day: int

    def blocked(self) -> list[Rect]:
        top, right, bottom, left = self.ui
        return [
            Rect(0, 0, WIDTH, top),
            Rect(0, HEIGHT - bottom, WIDTH, bottom),
            # Кнопки справа начинаются примерно с середины экрана.
            Rect(WIDTH - right, HEIGHT * 0.42, right, HEIGHT * 0.58),
            Rect(0, 0, left, HEIGHT),
        ]


PLATFORMS = {
    # https://developers.tiktok.com/docs/en/content-sharing-guidelines (около 15 публикаций в сутки)
    "tiktok": Platform("tiktok", "TikTok", (130, 140, 370, 40), 2200, 5, 600, 15),
    # https://developers.google.com/youtube/data/revision_history (100 загрузок в сутки на проект);
    # больше десятка роликов в день каналу не помогает, поэтому потолок ниже.
    "youtube": Platform("youtube", "YouTube Shorts", (130, 150, 380, 40), 100, 3, 180, 10),
}

#: https://support.google.com/youtube/answer/154235: разрешены статичная заставка спонсора
#: до 5 секунд и статичная плашка в последние 30 секунд; вшитая реклама не разрешена.
YOUTUBE_CARD_START = 5
YOUTUBE_CARD_END = 30

#: Темы, которые автопилот не берёт никогда.
RISKY = {
    "gambling": "Реклама казино и ставок: TikTok и YouTube её ограничивают, во многих странах за неё штрафуют. "
    "Каналы банят чаще всего именно за это.",
    "skins": "Кейсы и рулетки со скинами YouTube с 17 ноября 2025 считает азартными играми.",
}
