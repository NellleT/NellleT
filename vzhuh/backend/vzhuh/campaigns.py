"""Кампании: сколько платят, при каких условиях и пройдёт ли конкретный клип.

Условия каждой баннерки разные: порог просмотров, минимальная длина, с какой
секунды баннер должен быть виден. Если это считать руками, обязательно
что-нибудь забудется, и готовый ролик не засчитают.
"""

from __future__ import annotations

import re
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
    banner_mode: str = "overlay"  # overlay | card | insert
    banner_from: float = 0
    banner_width: float = 1
    insert_at: float = 0  # на какой секунде ролик замирает ради вставки
    insert_seconds: float = 0
    disclosed: bool = True
    ads_seen: bool = True  # человек посмотрел, нет ли на стриме чужой рекламы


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
    if rate.get("steps"):
        return _stepped(rate, views, 1 - float(rules.get("fee") or 0))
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


def _stepped(rate: dict, views: int, share: float) -> dict:
    """Конкурсы стримеров платят один раз за ролик: дошёл до ступени - получил её целиком."""
    steps = rate["steps"]
    done = [s for s in steps if s["views"] <= views]
    amount = round(done[-1]["amount"] * share, 2) if done else 0.0
    return {
        "state": "below" if not done else "capped" if len(done) == len(steps) else "earned",
        "amount": amount,
        "expected": amount or round(steps[0]["amount"] * share, 2),
        "currency": rate["currency"],
        "left": 0 if done else steps[0]["views"] - views,
    }


def claim(rules: dict, post: dict) -> dict | None:
    """Заявка на выплату: до какого дня её ждут и пора ли подавать. Пока порога нет, торопить незачем."""
    need = rules.get("claim") or {}
    if not (need.get("days") or need.get("url")):
        return None
    by = post["at"] + need["days"] * DAY if need.get("days") else None
    reached = post["status"] == "live" and post["payout"]["state"] in ("earned", "capped")
    return {
        "by": by,
        "url": need.get("url") or "",
        "done": bool(post["claimed"]),
        "due": reached and not post["claimed"],
    }


def too_late(claim: dict | None, payout: dict, now: int) -> bool:
    """Порог не набран, а заявку уже не примут: таких денег можно не ждать."""
    return bool(claim and claim["by"] and claim["by"] < now and payout["state"] == "below")


def per_thousand(rules: dict, platform: str, fx: dict[str, float]) -> float:
    """Ставка за 1000 просмотров в рублях, чтобы сравнивать кампании между собой."""
    rate = rate_for(rules, platform)
    if not rate:
        return 0.0
    amount, per = rate.get("amount"), rate.get("per")
    if rate.get("steps"):
        amount, per = rate["steps"][0]["amount"], rate["steps"][0]["views"]
    rub = amount * (1 if rate["currency"] == "RUB" else fx.get(rate["currency"], 0))
    return rub / per * 1000 * (1 - float(rules.get("fee") or 0))


def check(campaign: dict | None, clip: ClipFacts, now: int | None = None) -> list[Check]:
    """Проверка перед заливом: права, площадка, условия кампании."""
    now = now or int(time.time())
    out = [_rights(clip.rights)]
    place = policy.PLATFORMS[clip.platform]
    if clip.duration + clip.insert_seconds > place.max_seconds:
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
    if rules.get("cover_ads") and not clip.ads_seen:
        text = "Стример просит замазать рекламу на экране. Отметь её в «Кадре» или нажми «Рекламы нет»"
        out.append(Check("warn", "stream_ads", text))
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
    whole, window = need.get("whole_clip"), need.get("insert")
    if not clip.banner:
        return [Check("stop", "banner_missing", "Кампании нужен баннер, а его нет")] if whole or window else []
    if window:
        out += _insert(window, clip)
    if whole and clip.banner_mode != "overlay":
        kind = "заставка" if clip.banner_mode == "card" else "вставка"
        out.append(Check("stop", "banner_short", f"Кампания требует баннер почти весь ролик, а стоит {kind}"))
    latest = need.get("from")
    if whole and clip.banner_mode == "overlay" and latest is not None and clip.banner_from > latest:
        out.append(Check("stop", "banner_late", f"Баннер должен появиться не позже {latest:g}-й секунды"))
    if (least := need.get("width") or 0) and clip.banner_width < least - 0.005:
        text = f"Баннер должен занимать от {least:.0%} ширины, сейчас {clip.banner_width:.0%}"
        out.append(Check("stop", "banner_narrow", text))
    if clip.platform == "youtube" and clip.banner_mode != "card":
        accepted = "youtube_overlay" in (campaign["rules"].get("accepted") or [])
        what = "Вставка" if clip.banner_mode == "insert" else "Постоянный баннер"
        out.append(
            Check(
                "ok" if accepted else "warn",
                "youtube_overlay",
                f"Риск на YouTube принят: {what.lower()}"
                if accepted
                else f"YouTube прямо разрешает только заставку спонсора до {policy.YOUTUBE_CARD_START} с "
                f"и плашку в последние {policy.YOUTUBE_CARD_END} с. {what} на твой риск",
            )
        )
    return out


#: Короткий ролик вставка может прервать где угодно, кроме последних секунд.
INSERT_SHORT, INSERT_TAIL, INSERT_SLACK = 20, 3, 1


def insert_window(window: list[float], duration: float) -> tuple[float, float]:
    """Когда рекламодатель разрешает остановить ролик, в секундах от начала."""
    if duration < INSERT_SHORT:
        return 0.0, max(duration - INSERT_TAIL, 0.0)
    return float(window[0]), min(float(window[1]), duration - 1)


def _insert(window: list[float], clip: ClipFacts) -> list[Check]:
    if clip.banner_mode != "insert":
        return [Check("stop", "insert_missing", "Кампания платит за вставку в середине, а стоит обычный баннер")]
    if not clip.insert_seconds:
        return [Check("stop", "insert_silent", "Для вставки нужен видеобаннер, а загружена картинка")]
    first, last = insert_window(window, clip.duration)
    if first - INSERT_SLACK <= clip.insert_at <= last + INSERT_SLACK:
        return []
    return [Check("stop", "insert_place", f"Вставка должна начаться между {first:g}-й и {last:g}-й секундой")]


def verdict(checks: list[Check]) -> str:
    levels = {c.level for c in checks}
    return "stop" if "stop" in levels else "warn" if "warn" in levels else "ok"


class RulesError(ValueError):
    """Условия заполнены неверно; текст показывается человеку."""


def clean(rules: dict) -> dict:
    """Проверяет условия, пришедшие со страницы, и оставляет только известные поля."""
    rates = [_clean_rate(r) for r in rules.get("rates") or []]
    if not rates:
        raise RulesError("Добавь хотя бы одну ставку")
    out: dict = {"rates": rates}
    for key in ("min_views", "min_duration", "max_age_days", "cap_per_clip"):
        out[key] = max(float(rules.get(key) or 0), 0)
    if all(r.get("steps") for r in rates):
        out["min_views"] = float(min(r["steps"][0]["views"] for r in rates))
    out["fee"] = min(max(float(rules.get("fee") or 0), 0), 0.9)
    need = rules.get("banner") or {}
    out["banner"] = {}
    if need.get("insert"):
        first, last = sorted(max(float(t), 0) for t in need["insert"][:2])
        out["banner"] = {"insert": [first, last]}
    elif need.get("whole_clip"):
        out["banner"] = {"whole_clip": True, "from": max(float(need.get("from") or 0), 0)}
    if out["banner"] and need.get("width"):
        out["banner"]["width"] = min(max(float(need["width"]), 0.2), 1)
    must, claim = rules.get("must") or {}, rules.get("claim") or {}
    out["must"] = {
        "text": " ".join(str(must.get("text") or "").split())[:60],
        "tags": [t for t in (re.sub(r"\W+", "", str(t).lower()) for t in must.get("tags") or []) if t][:3],
        "title": bool(must.get("title")),
    }
    url = str(claim.get("url") or "").strip()
    if url and not url.startswith("https://"):
        raise RulesError("Ссылка на заявку должна начинаться с https://")
    out["claim"] = {"days": max(int(claim.get("days") or 0), 0), "url": url[:300]}
    out["cover_ads"] = bool(rules.get("cover_ads"))
    out["channels"] = [str(c) for c in rules.get("channels") or []]
    out["accepted"] = [c for c in rules.get("accepted") or [] if c == "youtube_overlay"]
    return out


def _clean_rate(rate: dict) -> dict:
    if rate.get("platform") not in policy.PLATFORMS or rate.get("currency") not in ("RUB", "USD", "USDT"):
        raise RulesError("Проверь площадку и валюту ставки")
    out = {"platform": rate["platform"], "currency": rate["currency"]}
    if rate.get("steps"):
        steps = sorted(({"views": int(s["views"]), "amount": float(s["amount"])} for s in rate["steps"]), key=_views)
        if len({s["views"] for s in steps}) < len(steps) or any(s["views"] <= 0 or s["amount"] <= 0 for s in steps):
            raise RulesError("У каждой ступени должны быть свои просмотры и сумма больше нуля")
        return {**out, "steps": steps[:12]}
    amount, per = float(rate["amount"]), int(rate["per"])
    if amount <= 0 or per <= 0:
        raise RulesError("Ставка должна быть больше нуля")
    more = {"from_views": int(rate["from_views"])} if rate.get("from_views") else {}
    return {**out, "amount": amount, "per": per, **more}


def _views(step: dict) -> int:
    return step["views"]


def _contest(name: str, login: str, steps: dict[int, int], *, key: str, source: str, note: str, **more) -> dict:
    """Конкурс нарезок: стример сам платит за ролики с собой, один раз за каждый и по ступеням."""
    rate = {
        "currency": more.pop("currency", "USD"),
        "steps": [{"views": views, "amount": amount} for views, amount in steps.items()],
    }
    return {
        "key": key,
        "name": f"{name}, конкурс нарезок",
        "category": "streamer",
        "source": source,
        "checked_at": "2026-12-25",
        "note": note,
        "channel": {"platform": "twitch", "login": login, "name": name} if login else None,
        "rules": {
            "rates": [{"platform": p, **rate} for p in more.pop("platforms", ("tiktok", "youtube"))],
            "channels": [f"twitch:{login}"] if login else [],
            "banner": {},
            **more,
        },
    }


#: Условия из открытых источников. Они меняются, поэтому у каждых есть дата проверки,
#: а интерфейс просит сверить их перед первым роликом.
PRESETS = [
    _contest(
        "Мокривский",
        "mokrivskyi",
        {100_000: 40, 250_000: 60, 500_000: 120, 1_000_000: 240},
        key="mokrivskyi",
        source="https://t.me/mokrivskiytiktok/6",
        note="Только TikTok и только новые стримы. Цены удвоили летом, 16.09.2026 продлили «на все последующие "
        "месяцы». Выплаты раз в две недели.",
        platforms=("tiktok",),
        must={"text": "twitch: mokrivskyi", "tags": ["mokrivskyi"]},
        claim={"days": 7, "url": "https://forms.gle/mDAGWmk5BymhFHWRA"},
        cover_ads=True,
    ),
    _contest(
        "Лева2к",
        "leva2k",
        {100_000: 30, 250_000: 50, 500_000: 100, 1_000_000: 200},
        key="leva2k",
        source="https://t.me/levatiktok/12",
        note="Платят каждую неделю. Ролики про конфликты и вырванные из контекста фразы не оплачивают.",
        must={"text": "twitch: leva2k", "tags": ["leva2k"]},
        claim={"days": 0, "url": "https://forms.gle/SgKyaoek5DDVGRd39"},
    ),
    _contest(
        "Subo",
        "",
        {100_000: 4000, 500_000: 12_000, 1_000_000: 25_000},
        key="subo",
        source="https://t.me/subo_narezki/610",
        note="Идёт с 25.07.2026, фонд 500 000 ₽ в месяц. Материал для нарезок последний раз выкладывали 02.11.2026, "
        "поэтому сначала спроси, жив ли конкурс. Полные правила лежат по ссылке в источнике.",
        currency="RUB",
        claim={"days": 0, "url": "https://t.me/narezki_subo"},
    ),
    _contest(
        "Эвелон",
        "evelone2004",
        {100_000: 15, 250_000: 25, 500_000: 50, 1_000_000: 100},
        key="evelone",
        source="https://t.me/EveloneTiktok/4",
        note="Платят примерно раз в месяц, последняя выплата была 30.11.2026. Иногда на неделю удваивают ставки, "
        "следи за каналом. Не больше двух аккаунтов.",
        must={"text": "twitch: evelone2004", "tags": ["evelone"], "title": True},
        claim={"days": 14, "url": "https://forms.gle/T4fgMUmD8KmwNDdWA"},
        cover_ads=True,
    ),
    _contest(
        "Строго",
        "strogo",
        {100_000: 15, 500_000: 50},
        key="strogo",
        source="https://t.me/strogotiktok/50",
        note="Платят около 3, 13 и 23 числа. В шапке профиля должен стоять твой ник в Telegram.",
        max_age_days=30,
        must={"text": "twitch: strogo", "tags": []},
        claim={
            "days": 7,
            "url": "https://docs.google.com/forms/d/e/1FAIpQLSffxPX81EuZpkKbGyOLqwp-xZY0w10JcTa7fegctNx-Vp4YAg/viewform",
        },
        cover_ads=True,
    ),
    {
        "key": "playerok-insert",
        "name": "Playerok, вставка со звуком",
        "category": "market",
        "source": "https://t.me/playerokclips",
        "checked_at": "2026-12-25",
        "note": "Ролик замирает, один раз играет их видео со звуком. Обычный баннер тогда не нужен. С 15.12 по 10.01 "
        "берут только новогодние креативы, они в канале.",
        "rules": {
            "rates": [{"platform": "tiktok", "per": 100_000, "amount": 700, "currency": "RUB"}],
            "min_views": 50_000,
            "banner": {"insert": [10, 20]},
            "claim": {"days": 30, "url": ""},
        },
    },
    {
        "key": "playerok",
        "name": "Playerok, баннер",
        "category": "market",
        "source": "https://t.me/playerokclips",
        "checked_at": "2026-12-25",
        "note": "Баннер это анимация на 13 секунд, она должна пройти целиком. С 15.12 по 10.01 берут только новогодние "
        "креативы. Shorts в открытом наборе сейчас нет.",
        "rules": {
            "rates": [{"platform": "tiktok", "per": 100_000, "amount": 450, "currency": "RUB"}],
            "min_views": 50_000,
            "min_duration": 17,
            "banner": {"whole_clip": True, "from": 3},
            "claim": {"days": 30, "url": ""},
        },
    },
    {
        "key": "funpay",
        "name": "FunPay ClipHub",
        "category": "market",
        "source": "https://t.me/funpay_cliphub/74",
        "checked_at": "2026-12-25",
        "note": "Ставки до 23.10.2026. С тех пор у «Нарезок игровых стримеров» своя категория, цифры в таблице по "
        "ссылке. Посторонний геймплей на пол-экрана не принимают.",
        "rules": {
            "rates": [
                {"platform": "youtube", "per": 100_000, "amount": 700, "currency": "RUB"},
                {"platform": "youtube", "per": 100_000, "amount": 750, "currency": "RUB", "from_views": 500_000},
                {"platform": "tiktok", "per": 100_000, "amount": 200, "currency": "RUB"},
            ],
            "min_views": 50_000,
            "min_duration": 24,
            "banner": {"whole_clip": True, "from": 3, "width": 0.9},
            "claim": {"days": 90, "url": "https://t.me/funpay_cliphub_bot"},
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
            "fee": 0.1,
            "banner": {},
        },
    },
]
