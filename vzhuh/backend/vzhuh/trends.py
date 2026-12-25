"""Что сейчас горячо: рост онлайна к обычному, скорость набора просмотров у клипов, темы."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from statistics import median

HOUR = 3600
STOP = set(
    """
это как что или для все всё ещё еще уже был была было были быть есть нет они она оно его её мой моя наш ваш
так там тут где когда если чтобы только очень самый самая после перед через без под над при про между
стрим стримы стримит эфир эфире сегодня день часть серия часов игра играем играю играет новый новая новое
clip clips stream live the and with for you
""".split()
)


def heat(snapshots: list[dict], clips: list[dict], now: int) -> dict:
    """Насколько канал горячее себя обычного. 50 - как всегда, 100 - взрыв."""
    snapshots = sorted(snapshots, key=lambda s: s["ts"])
    live = snapshots[-1] if snapshots and now - snapshots[-1]["ts"] < 1.5 * HOUR else None
    past = [s["viewers"] for s in snapshots if s["ts"] < now - 2 * HOUR and s["viewers"] > 0]
    reasons, points = [], 0.0

    if live and live["viewers"] and past:
        ratio = live["viewers"] / max(median(past), 1)
        points += 26 * math.tanh(math.log2(max(ratio, 0.1)) / 1.3)
        if ratio >= 1.25:
            reasons.append({"kind": "viewers", "text": f"Онлайн в {_ru(ratio)} раза выше обычного"})
        elif ratio <= 0.8:
            reasons.append({"kind": "viewers", "text": f"Онлайн ниже обычного: {round(ratio * 100)}%"})
    elif not live:
        points -= 8

    speed = velocity(clips, now)
    if speed:
        points += 24 * math.tanh(math.log10(1 + speed) / 3.2)
        if speed >= 100:
            text = f"Клипы зрителей набирают {round(speed, -1):,.0f} просмотров в час"
            reasons.append({"kind": "clips", "text": text.replace(",", " ")})
    return {
        "heat": round(min(max(50 + points, 0), 100)),
        "live": bool(live),
        "viewers": live["viewers"] if live else 0,
        "title": snapshots[-1]["title"] if snapshots else "",
        "game": snapshots[-1]["game"] if snapshots else "",
        "reasons": reasons,
        "spark": [s["viewers"] for s in snapshots[-48:]],
    }


def velocity(clips: Iterable[dict], now: int, hours: int = 36) -> float:
    """Просмотров в час у пяти самых быстрых свежих клипов."""
    speeds = [
        c["views"] / max((now - c["created_at"]) / HOUR, 1) for c in clips if 0 <= now - c["created_at"] <= hours * HOUR
    ]
    return sum(sorted(speeds, reverse=True)[:5])


def topics(clips: Iterable[dict], now: int, *, limit: int = 8) -> list[dict]:
    """Слова из названий клипов, которые за сутки всплыли у нескольких каналов сразу."""
    fresh: dict[str, dict] = {}
    before: dict[str, int] = {}
    for clip in clips:
        old = now - clip["created_at"] > 24 * HOUR
        for key, word in _words(clip["title"]).items():
            if old:
                before[key] = before.get(key, 0) + 1
                continue
            row = fresh.setdefault(key, {"word": word, "channels": set(), "views": 0, "clips": 0})
            row["channels"].add(clip["channel_id"])
            row["views"] += clip["views"]
            row["clips"] += 1
    out = []
    for key, row in fresh.items():
        burst = row["clips"] / (1 + before.get(key, 0) / 6)
        if len(row["channels"]) >= 2 and burst >= 2:
            out.append(
                {
                    "word": row["word"],
                    "channels": len(row["channels"]),
                    "clips": row["clips"],
                    "views": row["views"],
                    "score": burst * math.log10(row["views"] + 10),
                }
            )
    return sorted(out, key=lambda r: -r["score"])[:limit]


def _words(title: str) -> dict[str, str]:
    """Ключ - основа слова, чтобы «лестница» и «лестницу» считались вместе."""
    words = re.findall(r"[а-яёa-z]{4,}", title.lower())
    return {w[: max(len(w) - 2, 4)]: w for w in words if w not in STOP}


def _ru(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")
