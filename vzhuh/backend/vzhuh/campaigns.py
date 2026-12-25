"""Кампании: сколько платят, при каких условиях и пройдёт ли конкретный клип.

Условия каждой баннерки разные: порог просмотров, минимальная длина, с какой
секунды баннер должен быть виден. Если это считать руками, обязательно
что-нибудь забудется, и готовый ролик не засчитают.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from . import policy

DAY = 86_400
CATEGORIES = {
    "streamer": "Сам стример",
    "market": "Магазин игр и товаров",
    "brand": "Бренд",
    "gambling": "Казино и ставки",
    "skins": "Кейсы и скины",
}


@dataclass(frozen=True)
class Check:
    level: str  # ok | warn | stop
    code: str
    text: str


@dataclass(frozen=True)
class ClipFacts:
    platform: str
    duration: float
    created_at: int
    rights: str
    banner: bool = True
    banner_mode: str = "overlay"  # overlay | card
    banner_from: float = 0
    disclosed: bool = True


def rate_for(rules: dict, platform: str, views: int = 0) -> dict | None:
    """Ставка для площадки. Ступени вроде «от 500 000 дороже» задаются полем from_views."""
    fits = [r for r in rules.get("rates", []) if r["platform"] == platform]
    if not fits:
        return None
    open_now = [r for r in fits if r.get("from_views", 0) <= views]
    return (
        max(open_now, key=lambda r: r.get("from_views", 0))
        if open_now
        else min(fits, key=lambda r: r.get("from_views", 0))
    )


def payout(rules: dict, platform: str, views: int) -> dict:
    """Сколько заработал ролик и сколько просмотров осталось до порога."""
    rate = rate_for(rules, platform, views)
    if not rate:
        return {"state": "none", "amount": 0.0, "currency": "RUB", "left": 0}
    need = int(rules.get("min_views") or 0)
    raw = views / rate["per"] * rate["amount"] * (1 - float(rules.get("fee") or 0))
    cap = rules.get("cap_per_clip")
    amount = min(raw, cap) if cap else raw
    state = "below" if views < need else "capped" if cap and raw >= cap else "earned"
    return {
        "state": state,
        "amount": 0.0 if state == "below" else round(amount, 2),
        "expected": round(amount, 2),
        "currency": rate["currency"],
        "left": max(need - views, 0),
    }


def per_thousand(rules: dict, platform: str, fx: dict[str, float]) -> float:
    """Ставка за 1000 просмотров в рублях, чтобы сравнивать кампании между собой."""
    rate = rate_for(rules, platform)
    if not rate:
        return 0.0
    rub = rate["amount"] * (1 if rate["currency"] == "RUB" else fx.get(rate["currency"], 0))
    return rub / rate["per"] * 1000 * (1 - float(rules.get("fee") or 0))


def check(campaign: dict | None, clip: ClipFacts, now: int | None = None) -> list[Check]:
    """Проверка перед заливом: права, площадка, условия кампании."""
    now = now or int(time.time())
    out = [_rights(clip.rights)]
    place = policy.PLATFORMS[clip.platform]
    if clip.duration > place.max_seconds:
        out.append(Check("stop", "too_long", f"{place.name}: максимум {place.max_seconds} с"))
    if not campaign:
        out.append(Check("ok", "no_banner", "Без баннера: ролик на рост канала"))
        return out

    rules = campaign["rules"]
    if campaign["category"] in policy.RISKY:
        out.append(Check("warn", "risky", policy.RISKY[campaign["category"]]))
    if not rate_for(rules, clip.platform):
        out.append(Check("stop", "platform", f"Кампания не платит за {place.name}"))
    if (least := rules.get("min_duration") or 0) and clip.duration < least:
        out.append(Check("stop", "too_short", f"Нужно от {least:g} с, сейчас {clip.duration:.0f} с"))
    if (days := rules.get("max_age_days") or 0) and now - clip.created_at > days * DAY:
        out.append(Check("stop", "too_old", f"Клип старше {days} дней, его не засчитают"))
    out += _banner(campaign, clip)
    if not clip.disclosed:
        out.append(Check("stop", "no_label", "Нет пометки «Реклама»"))
    if all(c.level == "ok" for c in out):
        out.append(Check("ok", "rules", "Условия кампании выполнены"))
    return out


def _rights(rights: str) -> Check:
    return {
        "allowed": Check("ok", "rights", "Стример разрешил нарезки"),
        "campaign": Check("ok", "rights", "Нарезки разрешены условиями кампании"),
        "asked": Check("warn", "rights", "Ждём ответа стримера"),
        "forbidden": Check("stop", "rights", "Стример запретил нарезки"),
    }.get(rights, Check("warn", "rights", "Разрешения на нарезку нет: могут прислать страйк"))


def _banner(campaign: dict, clip: ClipFacts) -> list[Check]:
    need = campaign["rules"].get("banner") or {}
    out = []
    whole = need.get("whole_clip")
    if not clip.banner:
        return [Check("stop", "banner_missing", "Кампании нужен баннер, а его нет")] if whole else []
    if whole and clip.banner_mode == "card":
        out.append(Check("stop", "banner_short", "Кампания требует баннер почти весь ролик, а стоит заставка"))
    latest = need.get("from")
    if whole and clip.banner_mode == "overlay" and latest is not None and clip.banner_from > latest:
        out.append(Check("stop", "banner_late", f"Баннер должен появиться не позже {latest:g}-й секунды"))
    if clip.platform == "youtube" and clip.banner_mode == "overlay":
        accepted = "youtube_overlay" in (campaign["rules"].get("accepted") or [])
        out.append(
            Check(
                "ok" if accepted else "warn",
                "youtube_overlay",
                "Риск постоянного баннера на YouTube принят"
                if accepted
                else f"YouTube прямо разрешает только заставку спонсора до {policy.YOUTUBE_CARD_START} с "
                f"и плашку в последние {policy.YOUTUBE_CARD_END} с. Постоянный баннер на твой риск",
            )
        )
    return out


def verdict(checks: list[Check]) -> str:
    levels = {c.level for c in checks}
    return "stop" if "stop" in levels else "warn" if "warn" in levels else "ok"


#: Заготовки из открытых источников. Ставки меняются, поэтому у каждой есть дата проверки,
#: а интерфейс просит сверить условия перед первым роликом.
PRESETS = [
    {
        "key": "funpay",
        "name": "FunPay ClipHub",
        "category": "market",
        "source": "https://t.me/s/funpay_cliphub",
        "checked_at": "2026-12-25",
        "note": "Аниме 550 ₽, околоигровое 375 ₽ за 100 000. Вывод до 150 000 ₽, не чаще двух раз в неделю.",
        "rules": {
            "rates": [
                {"platform": "youtube", "per": 100_000, "amount": 750, "currency": "RUB"},
                {"platform": "tiktok", "per": 100_000, "amount": 200, "currency": "RUB"},
            ],
            "min_views": 50_000,
            "min_duration": 24,
            "max_age_days": 90,
            "banner": {"whole_clip": True, "from": 3},
        },
    },
    {
        "key": "playerok",
        "name": "Playerok UGC",
        "category": "market",
        "source": "https://t.me/s/playerokclips",
        "checked_at": "2026-12-25",
        "note": "Текущая ставка не подтверждена: в источниках от 400 до 600 ₽. Спроси у менеджера.",
        "rules": {
            "rates": [{"platform": "youtube", "per": 100_000, "amount": 400, "currency": "RUB"}],
            "min_views": 100_000,
            "min_duration": 0,
            "max_age_days": 0,
            "banner": {"whole_clip": True, "from": 3},
        },
    },
    {
        "key": "darebay",
        "name": "DareBay, кампания стримера",
        "category": "streamer",
        "source": "https://darebay.com/en/earnings/streamer-clip-rates",
        "checked_at": "2026-12-25",
        "note": "Ставка и потолок у каждой кампании свои, баннер обычно не нужен. Комиссия 10%, вывод от 10 USDT.",
        "rules": {
            "rates": [
                {"platform": "youtube", "per": 1000, "amount": 1, "currency": "USD"},
                {"platform": "tiktok", "per": 1000, "amount": 1, "currency": "USD"},
            ],
            "min_views": 2000,
            "min_duration": 0,
            "max_age_days": 0,
            "cap_per_clip": 100,
            "fee": 0.1,
            "banner": {},
        },
    },
    {
        "key": "contentrewards",
        "name": "Content Rewards",
        "category": "streamer",
        "source": "https://contentrewards.com/articles/clipping-payouts-explained",
        "checked_at": "2026-12-25",
        "note": "Медиана по кампаниям 1,10 $ за 1000. Чаще англоязычные: проверь, засчитывают ли русскую аудиторию.",
        "rules": {
            "rates": [
                {"platform": "youtube", "per": 1000, "amount": 1.1, "currency": "USD"},
                {"platform": "tiktok", "per": 1000, "amount": 1.1, "currency": "USD"},
            ],
            "min_views": 0,
            "min_duration": 0,
            "max_age_days": 0,
            "fee": 0.1,
            "banner": {},
        },
    },
]
