import random

import numpy as np

from vzhuh import chat
from vzhuh.chat import Message
from vzhuh.highlights import Options, ViewerClip, detect

CALM = ["привет всем", "какой ранг", "го катку", "что за музыка", "норм", "сколько стримит", "+"]
WILD = ["АХАХАХАХА", "ору", "ЧТООО", "жесть", "клип!!!", "KEKW", ")))))", "ну ты гений"]


def stream(peaks, minutes=40, lag=6, seed=1):
    """Ровный чат, в котором через lag секунд после каждого пика начинается безумие."""
    rnd = random.Random(seed)
    out = [
        Message(rnd.uniform(0, minutes * 60), f"u{rnd.randrange(400)}", rnd.choice(CALM)) for _ in range(minutes * 40)
    ]
    for peak in peaks:
        out += [
            Message(peak + lag + abs(rnd.gauss(0, 3)), f"p{rnd.randrange(300)}", rnd.choice(WILD)) for _ in range(110)
        ]
    return sorted(out, key=lambda m: m.t)


def sound(peaks, minutes=40, step=0.25, seed=2):
    rnd = np.random.default_rng(seed)
    loud = rnd.normal(-32, 2.0, int(minutes * 60 / step))
    for peak in peaks:
        a = int(peak / step)
        loud[a : a + 14] = -14
    return loud


def test_finds_planted_moments_and_nothing_else():
    peaks = [400, 1100, 1900]
    found = detect(stream(peaks), 2400, loud=sound(peaks)).moments
    assert len(found) == 3
    for moment, peak in zip(found, peaks):
        assert abs(moment.peak - peak) <= 4
        assert moment.start < peak - 6 and moment.end > peak + 6


def test_without_chat_a_long_shout_is_found_and_a_click_is_not():
    loud = sound([600, 1500])
    loud[4000:4003] = -8  # щелчок микрофона на 1000-й секунде
    result = detect([], 2400, loud=loud)
    assert [round(m.peak, -1) for m in result.moments] == [600, 1500]
    assert all(40 <= m.score <= 80 for m in result.moments)  # без чата уверенность ниже
    assert result.moments[0].reasons[0]["kind"] == "voice"
    assert not detect([], 2400, loud=sound([])).moments


def test_chat_may_cover_only_a_part_of_the_recording():
    late = [m for m in stream([1900]) if m.t > 1300]
    found = detect(late, 2400, loud=sound([500, 1900])).moments
    assert [round(m.peak, -2) for m in found] == [500, 1900]


def test_tiny_channel_still_gets_moments():
    rnd = random.Random(4)
    quiet = [Message(rnd.uniform(0, 2400), f"u{rnd.randrange(9)}", rnd.choice(CALM)) for _ in range(60)]
    found = detect(quiet, 2400, loud=sound([800])).moments
    assert [round(m.peak, -2) for m in found] == [800]


def test_measures_chat_delay_from_sound():
    peaks = [300, 700, 1200, 1700, 2100]
    result = detect(stream(peaks, lag=9), 2400, loud=sound(peaks))
    assert result.lag_measured and 8 <= result.lag <= 10


def test_one_spammer_is_not_a_moment():
    calm = stream([])
    spam = [Message(1200 + i * 0.05, "spammer", "АХАХАХА") for i in range(400)]
    assert detect(sorted(calm + spam, key=lambda m: m.t), 2400).moments == []


def test_viewer_clips_raise_a_quiet_spot():
    calm = stream([])
    clips = [ViewerClip(900, 30, 12_000), ViewerClip(905, 28, 4_000)]
    found = detect(calm, 2400, clips=clips).moments
    assert [m for m in found if 895 <= m.peak <= 940]
    assert any(r["kind"] == "clips" and "16 000" in r["text"] for r in found[0].reasons)


def test_length_limits_and_order():
    peaks = [200, 290, 380, 1500]
    found = detect(stream(peaks), 2400, options=Options(min_len=24, max_len=40)).moments
    assert [m.peak for m in found] == sorted(m.peak for m in found)
    for moment in found:
        assert 23.9 <= moment.end - moment.start <= 40.1
        assert moment.reasons


def test_empty_and_tiny_input():
    assert detect([], 600).moments == []
    assert detect([Message(1, "a", "ахаха")], 3).moments == []


def test_lexicon():
    assert all(map(chat.is_laugh, ["ахахах", "ХАХАХА", "ору", "оруу", "KEKW", "))))", "ржу не могу", "лол"]))
    assert not any(map(chat.is_laugh, ["ахах"[:2], "хорошо", "оружие", "папа", "охрана", "спасибо)"]))
    assert chat.is_ask("клип!!!") and chat.is_ask("сделайте нарезку") and not chat.is_ask("эклипс")
    assert chat.is_hype("ЖЕСТЬ") and chat.is_hype("что???") and not chat.is_hype("нормально")


def test_quote_needs_several_people():
    rows = [
        Message(1, "a", "он забыл сохраниться"),
        Message(2, "b", "Он забыл сохраниться!"),
        Message(3, "c", "он забыл сохраниться"),
        Message(4, "d", "ахахах"),
        Message(5, "e", "!команда да"),
    ]
    assert chat.top_quote(rows).lower() == "он забыл сохраниться"
    assert chat.top_quote(rows[:1]) == ""


def test_reads_foreign_chat_logs(tmp_path):
    youtube = (
        '{"replayChatItemAction":{"videoOffsetTimeMsec":"61000","actions":[{"addChatItemAction":'
        '{"item":{"liveChatTextMessageRenderer":{"message":{"runs":[{"text":"ахаха "},{"emoji":'
        '{"shortcuts":[":joy:"]}}]},"authorName":{"simpleText":"Вася"}}}}}]}}'
    )
    twitch = '{"video":{},"comments":[{"content_offset_seconds":12.5,"commenter":{"display_name":"Петя"},"message":{"body":"KEKW"}}]}'
    (tmp_path / "yt.json").write_text(youtube + "\nмусор\n", encoding="utf-8")
    (tmp_path / "tw.json").write_text(twitch, encoding="utf-8")
    assert chat.load(tmp_path / "yt.json") == [Message(61, "Вася", "ахаха :joy:")]
    assert chat.load(tmp_path / "tw.json") == [Message(12.5, "Петя", "KEKW")]


def test_ratio_reads_like_russian():
    from vzhuh.highlights import times

    assert [times(v) for v in (2.84, 3.0, 5.0, 12.4, 22)] == [
        "в 2,8 раза",
        "в 3 раза",
        "в 5 раз",
        "в 12 раз",
        "в 22 раза",
    ]
