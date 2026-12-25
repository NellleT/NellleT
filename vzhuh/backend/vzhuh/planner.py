"""Что резать и когда выпускать: спрос, права, деньги и собственная статистика."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import campaigns, policy

RIGHTS = {"allowed": 1.0, "campaign": 1.0, "asked": 0.55, "unknown": 0.4, "forbidden": 0.0}
SAFE = ("allowed", "campaign")  # с остальными автопилот не работает
MIN_GAP = 45 * 60
#: Новый аккаунт: неделю по одному ролику в день, вторую по два, дальше обычный темп.
WARMUP = ((7, 1), (14, 2))


def performance(posts: Iterable[dict]) -> dict[str, float]:
    """Во сколько раз ролики со стримером собирают больше среднего.

    Пара удачных роликов ещё ничего не значит, поэтому оценка тянется к единице,
    пока выпусков мало.
    """
    rows = [p for p in posts if p["status"] == "live" and p["views"] > 0]
    if not rows:
        return {}
    mean = sum(p["views"] for p in rows) / len(rows)
    by: dict[str, list[int]] = {}
    for post in rows:
        by.setdefault(post["channel_id"], []).append(post["views"])
    trust = 4
    return {key: round((sum(v) / mean + trust) / (len(v) + trust), 2) for key, v in by.items()}


def best_campaign(rows: Iterable[dict], channel_id: str, platforms: list[str], fx: dict[str, float]) -> dict | None:
    """Самая денежная из активных кампаний, которую можно ставить на этого стримера."""
    fits = [c for c in rows if c["active"] and c["category"] not in policy.RISKY and _suits(c, channel_id)]
    return max(fits, key=lambda c: income(c, platforms, fx), default=None)


def _suits(campaign: dict, channel_id: str) -> bool:
    only = campaign["rules"].get("channels") or []
    return channel_id in only if only else campaign["category"] != "streamer"


def income(campaign: dict | None, platforms: list[str], fx: dict[str, float]) -> float:
    """Рублей за 1000 просмотров в среднем по включённым площадкам."""
    if not campaign or not platforms:
        return 0.0
    return sum(campaigns.per_thousand(campaign["rules"], p, fx) for p in platforms) / len(platforms)


def priority(heat: float, rights: str, perf: float, rub: float) -> float:
    """Спрос важнее всего, деньги и опыт двигают порядок, запрет обнуляет."""
    return round(heat * RIGHTS.get(rights, 0.4) * min(max(perf, 0.5), 2) ** 0.5 * (1 + min(rub, 150) / 300), 1)


def day_limit(platform: str, day: date, fresh_since: str | None) -> int:
    """Сколько роликов можно выпустить за день с учётом разгона нового аккаунта."""
    limit = policy.PLATFORMS[platform].per_day
    if fresh_since:
        age = (day - date.fromisoformat(fresh_since)).days
        limit = min(limit, next((per_day for until, per_day in WARMUP if age < until), limit))
    return limit


def next_slot(
    taken: Iterable[dict], platform: str, slots: list[str], tz: str, now: int, fresh_since: str | None = None
) -> int:
    """Ближайшее свободное время выхода по часам аудитории."""
    zone = ZoneInfo(tz)
    times = sorted(p["at"] for p in taken if p["platform"] == platform and p["status"] != "failed")
    today = datetime.fromtimestamp(now, zone)
    for day in range(60):
        date = (today + timedelta(days=day)).date()
        used = sum(1 for t in times if datetime.fromtimestamp(t, zone).date() == date)
        if used >= day_limit(platform, date, fresh_since):
            continue
        for slot in sorted(slots):
            hour, minute = (int(x) for x in slot.split(":"))
            at = int(datetime(date.year, date.month, date.day, hour, minute, tzinfo=zone).timestamp())
            if at >= now + 300 and all(abs(at - t) >= MIN_GAP for t in times):
                return at
    return now + 3600


def best_hours(posts: Iterable[dict], tz: str) -> list[dict]:
    """В какие часы ролики собирают больше. Молчит, пока данных мало."""
    zone = ZoneInfo(tz)
    rows = [p for p in posts if p["status"] == "live" and p["views"] > 0]
    if len(rows) < 8:
        return []
    mean = sum(p["views"] for p in rows) / len(rows)
    by: dict[int, list[int]] = {}
    for post in rows:
        by.setdefault(datetime.fromtimestamp(post["at"], zone).hour, []).append(post["views"])
    out = [{"hour": h, "posts": len(v), "ratio": round(sum(v) / len(v) / mean, 2)} for h, v in by.items()]
    return sorted(out, key=lambda r: r["hour"])
