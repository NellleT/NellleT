from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from vzhuh import campaigns, layout, policy, speech
from vzhuh.campaigns import ClipFacts
from vzhuh.policy import Rect

RULES = {
    "rates": [
        {"platform": "youtube", "per": 100_000, "amount": 700, "currency": "RUB"},
        {"platform": "youtube", "per": 100_000, "amount": 750, "currency": "RUB", "from_views": 500_000},
    ],
    "min_views": 50_000,
    "min_duration": 24,
    "max_age_days": 90,
    "banner": {"whole_clip": True, "from": 3},
}
CAMPAIGN = {"category": "market", "rules": RULES}
DAY = campaigns.DAY


def facts(**kw):
    base = {"platform": "youtube", "duration": 30, "created_at": 1000 * DAY, "rights": "allowed", "banner_from": 3}
    return ClipFacts(**{**base, **kw})


def codes(campaign, clip, level=None):
    return {c.code for c in campaigns.check(campaign, clip, now=1001 * DAY) if level in (None, c.level)}


def test_payout_waits_for_threshold_then_uses_tier():
    low = campaigns.payout(RULES, "youtube", 49_000)
    assert low["state"] == "below" and low["amount"] == 0 and low["left"] == 1000 and low["expected"] == 343
    assert campaigns.payout(RULES, "youtube", 100_000)["amount"] == 700
    assert campaigns.payout(RULES, "youtube", 1_000_000)["amount"] == 7500
    assert campaigns.payout(RULES, "tiktok", 1_000_000)["state"] == "none"


def test_payout_cap_and_fee():
    rules = {
        "rates": [{"platform": "tiktok", "per": 1000, "amount": 1, "currency": "USD"}],
        "min_views": 2000,
        "cap_per_clip": 100,
        "fee": 0.1,
    }
    assert campaigns.payout(rules, "tiktok", 50_000)["amount"] == 45
    assert campaigns.payout(rules, "tiktok", 500_000) | {} == {
        "state": "capped",
        "amount": 100,
        "expected": 100,
        "currency": "USD",
        "left": 0,
    }
    assert campaigns.per_thousand(rules, "tiktok", {"USD": 80}) == pytest.approx(72)


STEPS = {
    "rates": [
        {
            "platform": "tiktok",
            "currency": "USD",
            "steps": [{"views": 100_000, "amount": 30}, {"views": 250_000, "amount": 50}],
        }
    ],
}


def test_contest_pays_by_steps_and_only_once():
    def pay(views):
        got = campaigns.payout(STEPS, "tiktok", views)
        return got["state"], got["amount"], got["expected"], got["left"]

    assert pay(99_000) == ("below", 0, 30, 1000)
    assert pay(100_000) == pay(249_999) == ("earned", 30, 30, 0)
    assert pay(9_000_000) == ("capped", 50, 50, 0)
    assert campaigns.per_thousand(STEPS, "tiktok", {"USD": 80}) == pytest.approx(24)
    assert campaigns.clean(STEPS)["min_views"] == 100_000


def test_insert_goes_where_the_advertiser_wants():
    offer = {"category": "market", "rules": {**RULES, "min_duration": 0, "banner": {"insert": [10, 20]}}}
    good = {"banner_mode": "insert", "insert_at": 12, "insert_seconds": 13}
    assert not codes(offer, facts(**good), "stop")
    assert codes(offer, facts(**good), "warn") == {"youtube_overlay"}
    assert "insert_place" in codes(offer, facts(**{**good, "insert_at": 25}), "stop")
    assert "insert_missing" in codes(offer, facts(banner_mode="overlay"), "stop")
    assert "insert_silent" in codes(offer, facts(**{**good, "insert_seconds": 0}), "stop")
    # Короткий ролик можно прервать где угодно, кроме последних трёх секунд.
    assert not codes(offer, facts(**{**good, "duration": 15, "insert_at": 5}), "stop")
    assert "insert_place" in codes(offer, facts(**{**good, "duration": 15, "insert_at": 14}), "stop")
    assert "too_long" in codes(offer, facts(**{**good, "duration": 170}), "stop")


def test_narrow_banner_is_noticed():
    offer = {"category": "market", "rules": {**RULES, "banner": {"whole_clip": True, "from": 3, "width": 0.9}}}
    assert "banner_narrow" in codes(offer, facts(banner_width=0.8), "stop")
    assert "banner_narrow" not in codes(offer, facts(banner_width=0.9))
    for kind in layout.LAYOUTS:
        assert layout.place_banner(kind, 5, ["tiktok", "youtube"], least=0.9)["w"] >= 0.9


def test_new_account_goes_slow():
    from vzhuh import planner

    zone, start = "Europe/Moscow", 1_798_000_000
    slots, taken = ["12:00", "16:00", "20:00"], []
    first = datetime.fromtimestamp(start, ZoneInfo(zone)).date()
    for _ in range(24):
        at = planner.next_slot(taken, "tiktok", slots, zone, start, str(first))
        taken.append({"platform": "tiktok", "status": "planned", "at": at})
    days = Counter((datetime.fromtimestamp(p["at"], ZoneInfo(zone)).date() - first).days for p in taken)
    assert [days[d] for d in range(1, 7)] == [1] * 6 and [days[d] for d in range(7, 14)] == [2] * 7
    assert days[14] == 3
    # Старый аккаунт идёт обычным темпом.
    assert planner.day_limit("tiktok", first, None) == planner.day_limit("tiktok", first, "2020-01-01") == 15


def test_checks_catch_what_a_person_forgets():
    assert {"too_short"} <= codes(CAMPAIGN, facts(duration=20), "stop")
    assert {"banner_late"} <= codes(CAMPAIGN, facts(banner_from=5), "stop")
    assert {"banner_missing"} <= codes(CAMPAIGN, facts(banner=False), "stop")
    assert {"banner_short"} <= codes(CAMPAIGN, facts(banner_mode="card"), "stop")
    assert {"no_label"} <= codes(CAMPAIGN, facts(disclosed=False), "stop")
    assert {"platform"} <= codes(CAMPAIGN, facts(platform="tiktok"), "stop")
    assert {"too_old"} <= codes(CAMPAIGN, facts(created_at=900 * DAY), "stop")
    assert {"rights"} <= codes(CAMPAIGN, facts(rights="forbidden"), "stop")
    assert {"youtube_overlay"} == codes(CAMPAIGN, facts(), "warn")


def test_accepted_risk_becomes_ok_but_gambling_never_does():
    accepted = {"category": "market", "rules": {**RULES, "accepted": ["youtube_overlay"]}}
    assert campaigns.verdict(campaigns.check(accepted, facts(), now=1001 * DAY)) == "ok"
    casino = {"category": "gambling", "rules": {**RULES, "accepted": ["youtube_overlay", "risky"]}}
    assert campaigns.verdict(campaigns.check(casino, facts(), now=1001 * DAY)) == "warn"


def test_presets_are_complete():
    for preset in campaigns.PRESETS:
        assert preset["category"] in campaigns.CATEGORIES and preset["category"] not in policy.RISKY
        assert preset["source"].startswith("https://") and preset["checked_at"]
        assert all(r["platform"] in policy.PLATFORMS for r in preset["rules"]["rates"])
        assert campaigns.clean(campaigns.clean(preset["rules"])) == campaigns.clean(preset["rules"])
        assert campaigns.per_thousand(preset["rules"], "tiktok", {"USD": 80}) > 0


@pytest.mark.parametrize("kind", ["split", "fill", "blur"])
@pytest.mark.parametrize("cam", [Rect(0.02, 0.62, 0.24, 0.34), Rect(0.74, 0.02, 0.24, 0.34), None])
def test_banner_stays_visible(kind, cam):
    spot = layout.place_banner(kind, 5, ["tiktok", "youtube"], cam=cam)
    box = Rect(spot["x"] * 1080, spot["y"] * 1920, spot["w"] * 1080, spot["h"] * 1920)
    for name in ("tiktok", "youtube"):
        assert sum(box.overlap(r) for r in policy.PLATFORMS[name].blocked()) < 0.02
    if who := layout.face(kind, cam, 16 / 9):
        assert box.overlap(who) < 0.05
    assert box.overlap(layout.subtitles_box(kind)) == 0


def test_crops_keep_proportions_and_stay_inside():
    for kind in layout.LAYOUTS:
        for slot in layout.slots(kind, 16 / 9, Rect(0.7, 0.6, 0.3, 0.4), 0.95):
            assert slot.src.x >= -1e-9 and slot.src.right <= 1 + 1e-9
            assert slot.src.y >= -1e-9 and slot.src.bottom <= 1 + 1e-9
            assert slot.src.w * 16 / 9 / slot.src.h == pytest.approx(slot.dst.w / slot.dst.h, rel=0.01)


def test_swears_without_false_alarms():
    bad = ["бля", "блять,", "нахуй", "охуеть", "заебал", "ЁБАНЫЙ", "пиздец", "долбоёб", "сука!", "мудак", "подъебал"]
    good = [
        "рубля",
        "себе",
        "тебя",
        "хлеб",
        "учёба",
        "победа",
        "употреблять",
        "хуже",
        "художник",
        "сукно",
        "небо",
        "оскорблять",
        "бляха",
        "обед",
        "вебинар",
        "веб",
        "вебка",
        "ребята",
        "требовать",
        "мебель",
    ]
    assert [w for w in bad if not speech.is_swear(w)] == []
    assert [w for w in good if speech.is_swear(w)] == []
    assert speech.mask("блять,") == "б****,"


def test_subtitles_are_short_and_escaped():
    words = [speech.Word(i * 0.3, 0.25, w) for i, w in enumerate("ну {куда} ты прыгаешь опять бля".split())]
    text = speech.ass(words, 1200, beep=True)
    events = [line for line in text.splitlines() if line.startswith("Dialogue")]
    assert len(events) == len(words) and "{КУДА}" not in text and "Б**" in text
    assert all(len(line) <= 3 for line in speech.group(words))


def test_hook_keeps_only_what_the_font_can_draw():
    from vzhuh.overlay import drawable

    assert drawable("Он не сохранился 😂 → 5000 ₽ «всё» ё…") == "Он не сохранился 5000 руб. «всё» ё…"


def test_titles_do_not_repeat_and_fit():
    from vzhuh.captions import Facts, template

    reasons = [{"kind": "voice", "value": 20}, {"kind": "laugh", "value": 22}, {"kind": "surge", "value": 5}]
    facts = Facts(name="Кефирыч", game="Прыг", quote="верните деда", reasons=reasons)
    first = template(facts).titles
    second = template(Facts(**{**vars(facts), "shown": first})).titles
    assert len({*first, *second}) == 6
    assert all(len(t) <= 80 for t in first + second)
    assert any("22 человека засмеялись" in t for t in first + second)
    assert len(template(Facts(name="Кто-то")).titles) == 3


def test_copied_example_env_keeps_defaults(monkeypatch):
    from vzhuh import config

    example = config.PROJECT / ".env.example"
    names = [
        line.split("=")[0]
        for line in example.read_text(encoding="utf-8").splitlines()
        if "=" in line and line[0] != "#"
    ]
    for name in names:
        monkeypatch.setenv(name, "")
    got = config.load()
    assert got.data == config.PROJECT / "data" and got.twitch_downloader == "TwitchDownloaderCLI"
    assert got.whisper_model == "small" and got.password == "" and not any(got.connections().values())
