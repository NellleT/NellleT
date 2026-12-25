"""Откуда берутся стримы. У каждого источника одинаковые четыре умения."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np


class SourceError(RuntimeError):
    """Источник не отдал данные; текст показывается человеку."""


@dataclass(frozen=True)
class StreamInfo:
    platform: str
    login: str
    name: str
    external_id: str
    title: str
    duration: float
    url: str
    started_at: int | None = None
    game: str = ""


class Source(Protocol):
    """Сначала берём лёгкое (чат и звук), а видео тянем только кусками под моменты."""

    def info(self, url: str) -> StreamInfo: ...

    def chat(self, stream: dict, folder: Path) -> Path | None: ...

    def loudness(self, stream: dict, folder: Path) -> np.ndarray | None: ...

    def piece(self, stream: dict, start: float, end: float, out: Path) -> tuple[Path, float, float]:
        """Возвращает файл и границы, которые он на самом деле покрывает."""
        ...
