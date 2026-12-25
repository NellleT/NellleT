"""Наполнение демо-режима. Все каналы, магазины и цифры здесь выдуманы."""

from __future__ import annotations

import math
import random

from .campaigns import payout
from .db import now
from .service import Service
from .sources import demo

HOUR, DAY = 3600, 86_400

# имя, площадка, обычный онлайн, во сколько раз сейчас больше, права, пометка, игра, клипы зрителей
CHANNELS = [
    (
        "kefirych",
        "Кефирыч",
        "twitch",
        4200,
        2.6,
        "allowed",
        "Разрешил в личке, просит ставить ник",
        "Прыг",
        [
            ("упал за метр до финиша", 41_200, 9),
            ("чихнул и упал с лестницы", 18_700, 7),
            ("лицо когда не сохранился", 6_100, 20),
        ],
    ),
    (
        "tihiy_ded",
        "Тихий Дед",
        "youtube",
        1800,
        3.1,
        "campaign",
        "Сам платит за нарезки",
        "Подвал 2",
        [("дед разбудил весь дом", 52_800, 11), ("дед против двери", 9_400, 5), ("валидол в студию", 3_300, 15)],
    ),
    (
        "poltora_zemlekopa",
        "Полтора Землекопа",
        "twitch",
        3100,
        1.2,
        "allowed",
        "Можно всем, правила в описании канала",
        "Кубометр",
        [("станция уехала", 22_500, 13), ("не трогай рычаг", 7_900, 26)],
    ),
    (
        "gde_moy_loot",
        "Где Мой Лут",
        "twitch",
        1500,
        2.0,
        "allowed",
        "",
        "Подвал 2",
        [("испугался двери и упал со стула", 14_300, 6), ("нашёл лут под лестницей", 2_100, 12)],
    ),
    (
        "nochnoy_zhor",
        "Ночной Жор",
        "youtube",
        900,
        4.4,
        "unknown",
        "",
        "Готовка в три ночи",
        [("пельмени атакуют", 33_900, 4), ("разбудил соседа блендером", 11_200, 8)],
    ),
    (
        "mama_v_diskorde",
        "Мама в дискорде",
        "twitch",
        6500,
        1.1,
        "unknown",
        "",
        "Просто общение",
        [("мама нашла мьют", 8_800, 22)],
    ),
    (
        "babushka_online",
        "Бабушка Онлайн",
        "twitch",
        5200,
        1.6,
        "forbidden",
        "Против чужих каналов с нарезками",
        "Танкобол",
        [("бабушка забила с центра", 27_400, 10)],
    ),
    (
        "sosed_snizu",
        "Сосед Снизу",
        "twitch",
        2400,
        0.7,
        "asked",
        "Написал 2 дня назад",
        "Танкобол",
        [("сосед стучит по батарее", 1_900, 18)],
    ),
]

TITLES = {
    "gde_moy_loot": "Прохожу хоррор на минимальной громкости",
    "nochnoy_zhor": "Варю борщ для всего подъезда",
    "mama_v_diskorde": "Разбираем ваши скриншоты с мамой",
    "babushka_online": "Бабушка вышла в рейтинг",
    "sosed_snizu": "Катаем, пока соседи не стучат",
}

PAST = {
    "twitch:kefirych": [
        "Прыжок веры не удался",
        "Он опять не сохранился",
        "Скоростное прохождение вниз",
        "Кот прошёл уровень за него",
        "Чат посчитал смерти: 214",
    ],
    "youtube:tihiy_ded": ["Дед и шкаф, часть вторая", "Дед услышал шаги", "Дед дал отпор лопатой", "Кто выключил свет"],
    "twitch:poltora_zemlekopa": ["Тоннель вышел в чужой дом", "Кирка утонула в лаве", "Потеряли второго землекопа"],
    "twitch:gde_moy_loot": ["Два часа искал ключ в руке", "Сундук оказался дверью"],
}


def fill(service: Service) -> None:
    """Заполняет пустую демо-базу. Повторный запуск ничего не трогает."""
    db = service.db
    if db.one("SELECT 1 AS yes FROM channels"):
        return
    rnd, at = random.Random(12), now()
    for login, name, platform, usual, ratio, rights, note, game, clips in CHANNELS:
        key = service.save_channel(platform, login, name, rights=rights, rights_note=note)
        if login in {s.login for s in demo.SHOWS.values()}:
            db.update(
                "channels",
                key,
                look={"cam": demo.CAM, "layout": "split"},
                watch=int(login in ("kefirych", "tihiy_ded")),
            )
        title = next((s.title for s in demo.SHOWS.values() if s.login == login), TITLES.get(login, game))
        for i in range(96):
            ago = (95 - i) * HOUR / 2
            rise = 1 + (ratio - 1) / (1 + math.exp((ago - 2.2 * HOUR) / (0.7 * HOUR)))
            wave = 1 + 0.18 * math.sin(i / 48 * 2 * math.pi) + rnd.uniform(-0.07, 0.07)
            db.insert(
                "snapshots",
                channel_id=key,
                ts=int(at - ago) - 60,
                viewers=int(usual * wave * rise),
                title=title,
                game=game,
            )
        show = next((s for s in demo.SHOWS.values() if s.login == login), None)
        spots = sorted((e for e in show.events if e.clips), key=lambda e: -e.power) if show else []
        for i, (text, views, hours) in enumerate(clips):
            spot = spots[i] if i < len(spots) else None
            db.insert(
                "viewer_clips",
                id=f"{login}-{i}",
                channel_id=key,
                title=text,
                game=game,
                views=views,
                created_at=at - hours * HOUR,
                duration=30,
                vod_id=show.key if spot else None,
                vod_offset=spot.at - 12 if spot else None,
            )

    shop = service.save_campaign(
        {
            "name": "Лутовоз",
            "advertiser": "ООО «Лутовоз» (выдумано)",
            "category": "market",
            "label": "Реклама. ООО «Лутовоз» (демо)",
            "link": "https://example.com/lutovoz",
            "note": "Условия похожи на настоящие магазины ключей: порог, минимум 24 секунды, баннер с третьей секунды.",
            "rules": {
                "rates": [
                    {"platform": "youtube", "per": 100_000, "amount": 750, "currency": "RUB"},
                    {"platform": "tiktok", "per": 100_000, "amount": 200, "currency": "RUB"},
                ],
                "min_views": 50_000,
                "min_duration": 24,
                "max_age_days": 90,
                "banner": {"whole_clip": True, "from": 3},
                "claim": {"days": 30, "url": "https://example.com/lutovoz/zayavka"},
            },
        }
    )
    picture = service.config.media / "banners" / "source.png"
    demo.draw_banner(picture)
    service.set_banner(shop["id"], picture)
    ded = service.save_campaign(
        {
            "name": "Тихий Дед платит сам",
            "advertiser": "Тихий Дед",
            "category": "streamer",
            "label": "Реклама",
            "note": "Баннер не нужен, важен ник в названии. Комиссия площадки 10%.",
            "rules": {
                "rates": [{"platform": p, "per": 1000, "amount": 1, "currency": "USD"} for p in ("youtube", "tiktok")],
                "min_views": 2000,
                "cap_per_clip": 100,
                "fee": 0.1,
                "channels": ["youtube:tihiy_ded"],
            },
        }
    )

    crew = service.save_campaign(
        {
            "name": "Полтора Землекопа, конкурс нарезок",
            "advertiser": "Полтора Землекопа",
            "category": "streamer",
            "label": "Реклама",
            "note": "Платят один раз за ролик. Просят закрывать рекламу на экране и ставить ник в начало описания.",
            "rules": {
                "rates": [
                    {
                        "platform": p,
                        "currency": "RUB",
                        "steps": [
                            {"views": 50_000, "amount": 1500},
                            {"views": 100_000, "amount": 3000},
                            {"views": 500_000, "amount": 9000},
                        ],
                    }
                    for p in ("youtube", "tiktok")
                ],
                "must": {"text": "twitch: poltora_zemlekopa", "tags": ["землекопы"], "title": True},
                "claim": {"days": 14, "url": "https://example.com/zemlekopy/zayavka"},
                "cover_ads": True,
                "channels": ["twitch:poltora_zemlekopa"],
            },
        }
    )
    insert = service.save_campaign(
        {
            "name": "Лутовоз, вставка со звуком",
            "advertiser": "ООО «Лутовоз» (выдумано)",
            "category": "market",
            "label": "Реклама. ООО «Лутовоз» (демо)",
            "note": "Ролик замирает, один раз играет их видео. Платят больше, но часть зрителей на паузе уйдёт.",
            "rules": {
                "rates": [{"platform": "tiktok", "per": 100_000, "amount": 700, "currency": "RUB"}],
                "min_views": 50_000,
                "banner": {"insert": [10, 20]},
                "claim": {"days": 30, "url": "https://example.com/lutovoz/zayavka"},
            },
        }
    )
    movie = service.config.media / "banners" / "insert.mp4"
    demo.draw_insert(movie, service.config.ffmpeg)
    service.set_banner(insert["id"], movie)

    good_hours = {12: 0.7, 16: 0.9, 19: 1.35, 21: 1.6}
    for key, titles in PAST.items():
        stream = db.insert(
            "streams",
            channel_id=key,
            source="demo",
            external_id=f"past-{key}",
            title="Прошлые эфиры",
            duration=7200,
            status="past",
            created_at=at - 40 * DAY,
        )
        pull = {"twitch:kefirych": 1.5, "youtube:tihiy_ded": 1.9}.get(key, 0.8)
        for i, title in enumerate(titles):
            offer = {"youtube:tihiy_ded": ded, "twitch:poltora_zemlekopa": crew}.get(key, shop)
            moment = db.insert(
                "moments",
                stream_id=stream,
                peak=100 + 300 * i,
                start=80 + 300 * i,
                end=112 + 300 * i,
                score=70,
                status="kept",
                edit={"title": title, "titles": [title], "tags": []},
                campaign_id=offer["id"],
                created_at=at - 40 * DAY,
            )
            for platform, share in (("youtube", 1.0), ("tiktok", 0.45)):
                hour = rnd.choice(list(good_hours))
                day = (at + 3 * HOUR) // DAY - rnd.randrange(2, 34)
                views = int(rnd.lognormvariate(10.9, 0.85) * pull * share * good_hours[hour])
                db.insert(
                    "posts",
                    moment_id=moment,
                    platform=platform,
                    route="manual",
                    status="live",
                    at=day * DAY - 3 * HOUR + hour * HOUR + 1200,
                    views=views,
                    # Старые заявки уже поданы, но только там, где порог набран.
                    claimed=int(day < at // DAY - 9 and payout(offer["rules"], platform, views)["state"] != "below"),
                    created_at=at - 40 * DAY,
                )
    # В демо автопилот включён полностью, но берёт понемногу: видно и его работу, и свою.
    service.save_settings({"autopilot": 2, "per_stream": 2})
    # На ленте первым открывается последний добавленный эфир: пусть это будет тот, где уже стоит баннер.
    for show in reversed(demo.SHOWS.values()):
        service.add_link(f"demo:{show.key}")
