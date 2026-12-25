"""Ненастоящий эфир для проверки всей цепочки без ключей и чужого видео.

Рисует пиксельную игру, вебку с человечком, звук и чат, в которых заранее
известно, где случилось интересное. Кусок любого места многочасовой «записи»
собирается по запросу, точно так же, как настоящий источник качает его из сети.
"""

from __future__ import annotations

import math
import random
import subprocess
import tempfile
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import chat as chat_mod
from .. import media
from ..chat import Message
from ..config import Config
from ..overlay import FONT
from . import SourceError, StreamInfo

FPS = 20
SIZE = (640, 360)
CAM = {"x": 14 / 640, "y": 230 / 360, "w": 156 / 640, "h": 116 / 360}
#: Плашка выдуманного казино поверх игры: такую стримеры и просят закрывать в нарезках.
AD = {"x": 200 / 640, "y": 14 / 360, "w": 200 / 640, "h": 50 / 360}


@dataclass(frozen=True)
class Event:
    at: float
    kind: str  # fail | win | scare
    power: float
    quote: str
    speech: str
    clips: int = 0


@dataclass(frozen=True)
class Show:
    key: str
    login: str
    name: str
    platform: str
    title: str
    game: str
    hours: float
    look: dict
    events: tuple[Event, ...] = field(default=())
    ad: str = ""

    @property
    def duration(self) -> float:
        return self.hours * 3600


SHOWS = {
    "kefir": Show(
        "kefir",
        "kefirych",
        "Кефирыч",
        "twitch",
        "Прыг без смертей (это неправда)",
        "Прыг",
        2.7,
        {
            "sky": ["#7fd0c8", "#d9efe2"],
            "hill": "#4f9f8c",
            "ground": "#8a5a3c",
            "wall": "#33506b",
            "skin": "#f0c39c",
            "hair": "#c8542f",
            "shirt": "#f2efe6",
            "people": 1,
        },
        (
            Event(
                1312,
                "fail",
                0.75,
                "он не сохранился",
                "Так спокойно я всё просчитал сейчас будет красиво НЕТ НЕТ НЕТ куда ты прыгнул",
            ),
            Event(
                2954, "win", 0.6, "дед одобряет", "Держите меня семеро я это сделал с первого раза ладно с сорокового"
            ),
            Event(
                4127,
                "fail",
                1.0,
                "три часа в никуда",
                "Три часа ребята три часа я шёл к этому прыжку и я чихнул я просто чихнул",
                3,
            ),
            Event(
                5480,
                "win",
                0.55,
                "кто его пустил",
                "Смотрите как умеют профессионалы ой оно само получилось никому не говорите",
            ),
            Event(
                6893,
                "fail",
                0.85,
                "кнопка виновата",
                "Это не я это кнопка залипла честное слово клавиатура куплена вчера",
                2,
            ),
            Event(8335, "win", 0.9, "верните деда", "Рекорд это рекорд мама я в телевизоре мама выключи телевизор", 1),
        ),
    ),
    "ded": Show(
        "ded",
        "tihiy_ded",
        "Тихий Дед",
        "youtube",
        "Дед осваивает хоррор. Не орать, внуки спят",
        "Подвал 2",
        1.9,
        {
            "sky": ["#26313c", "#4a5a5e"],
            "hill": "#1d262d",
            "ground": "#39433f",
            "wall": "#5b4a3a",
            "skin": "#e8bfa0",
            "hair": "#e9e7e2",
            "shirt": "#6d7f4e",
            "people": 1,
            "beard": True,
        },
        (
            Event(
                934,
                "scare",
                0.7,
                "внуки проснулись",
                "Здесь никого нет тихо спокойно я в армии и не такое видел А КТО ЭТО",
            ),
            Event(
                2475,
                "scare",
                1.0,
                "дед всех разбудил",
                "Я просто открою дверь это просто дверь обычная дверь МАТЬ МОЯ ЖЕНЩИНА",
                4,
            ),
            Event(
                3702, "win", 0.5, "дед киберспортсмен", "Вот так вот внучок лопатой по-нашему без всяких ваших прицелов"
            ),
            Event(
                5241,
                "scare",
                0.8,
                "он ушёл за валидолом",
                "Всё перерыв дед пошёл за валидолом никуда не расходитесь ОПЯТЬ ТЫ",
                2,
            ),
        ),
    ),
    "metro": Show(
        "metro",
        "poltora_zemlekopa",
        "Полтора Землекопа",
        "twitch",
        "Строим метро в кубах, день 40",
        "Кубометр",
        3.2,
        {
            "sky": ["#f0c36d", "#f6e7c1"],
            "hill": "#c08a4a",
            "ground": "#6a6f76",
            "wall": "#7a3e48",
            "skin": "#d9a77c",
            "hair": "#2c2a29",
            "shirt": "#e0b23c",
            "people": 2,
        },
        (
            Event(
                1788, "fail", 0.6, "станция всё", "Не трогай этот рычаг я сказал не трогай этот рычаг ты потрогал рычаг"
            ),
            Event(
                4406,
                "fail",
                0.95,
                "сорок дней насмарку",
                "Сорок дней мы строили эту станцию и она уехала станция уехала ребята",
                3,
            ),
            Event(6120, "win", 0.65, "поезд приехал", "Едет он едет сам смотрите двери открываются осторожно красота"),
            Event(
                8011, "fail", 0.7, "кто дал ему тнт", "Я думал это лампочка оно похоже на лампочку почему оно тикает"
            ),
            Event(
                10240,
                "win",
                0.5,
                "премию этому человеку",
                "Туннели сошлись миллиметр в миллиметр я сейчас заплачу честно",
            ),
        ),
        ad="КАЗИНО ТРИ ЛОПАТЫ",
    ),
}

CALM = [
    "привет всем",
    "какой ранг",
    "сколько стримит уже",
    "что за песня",
    "го дальше",
    "норм",
    "+",
    "-",
    "я с обеда смотрю",
    "как настроение",
    "кто с телефона",
    "музыку потише",
    "а когда розыгрыш",
    "лайк",
    "сегодня до скольки",
    "хорошо идёт",
    "я только зашёл, что было",
    "звук отличный",
    "зачем направо",
    "там секрет слева",
    "терпим",
    "красиво",
    "интересно",
]
LAUGHS = [
    "АХАХАХАХА",
    "ахахах",
    "ору",
    "ОРУУУ",
    "KEKW",
    "KEKW KEKW",
    "))))))",
    "ржу не могу",
    "хахахаха",
    "лоол",
    "LULW",
    "я плачу ахаха",
]
HYPES = ["ЧТООО", "жесть", "ЖЕСТЬ", "вау", "ничего себе", "красавчик", "ПОГ", "ЛЕГЕНДА", "это имба", "не может быть!!!"]
ASKS = ["КЛИП", "клипаните", "сделайте клип!!", "клип срочно", "в нарезку"]
CRIES = {"fail": LAUGHS * 3 + HYPES, "win": HYPES * 2 + LAUGHS, "scare": LAUGHS * 2 + HYPES * 2}


def show_of(stream: dict) -> Show:
    try:
        return SHOWS[str(stream["external_id"]).split("-")[0]]
    except KeyError as exc:
        raise SourceError("Такого демо-эфира нет") from exc


class DemoSource:
    def __init__(self, config: Config):
        self.config = config

    def info(self, url: str) -> StreamInfo:
        show = SHOWS.get(url.removeprefix("demo:"))
        if not show:
            raise SourceError("В демо-режиме чужие ссылки не качаются. Запусти без --demo")
        return StreamInfo(
            show.platform, show.login, show.name, show.key, show.title, show.duration, url, game=show.game
        )

    def chat(self, stream: dict, folder: Path) -> Path | None:
        path = folder / "chat.jsonl"
        chat_mod.save(path, messages(show_of(stream)))
        return path

    def loudness(self, stream: dict, folder: Path) -> np.ndarray | None:
        return loudness(show_of(stream))

    def piece(self, stream: dict, start: float, end: float, out: Path) -> tuple[Path, float, float]:
        draw_piece(show_of(stream), start, end, out, self.config.ffmpeg)
        return out, start, end


def messages(show: Show, seed: int = 7) -> list[Message]:
    rnd = random.Random(f"{show.key}{seed}")
    total = show.duration
    out: list[Message] = []
    t = 0.0
    while t < total:
        # Обычный чат живёт волнами: то густо, то пусто.
        rate = 0.55 + 0.35 * math.sin(t / 700 + seed) + 0.2 * math.sin(t / 163)
        t += rnd.expovariate(max(rate, 0.12))
        out.append(Message(t, f"зритель{rnd.randrange(1400)}", rnd.choice(CALM)))
    for _ in range(int(show.hours * 7)):
        # Мелкие всплески, которые моментом считаться не должны.
        at = rnd.uniform(120, total - 120)
        if all(abs(at - e.at) > 150 for e in show.events):
            out += [
                Message(at + rnd.uniform(0, 5), f"зритель{rnd.randrange(1400)}", rnd.choice(CALM + LAUGHS[:2]))
                for _ in range(rnd.randrange(5, 11))
            ]
    for event in show.events:
        size = int(150 * event.power)
        for _ in range(size):
            at = event.at + 6 + rnd.gammavariate(2.0, 3.2)
            pool = CRIES[event.kind] + (ASKS if rnd.random() < 0.3 else [])
            text = event.quote if rnd.random() < 0.14 else rnd.choice(pool)
            out.append(Message(at, f"зритель{rnd.randrange(1400)}", text))
    return sorted((m for m in out if 0 <= m.t < total), key=lambda m: m.t)


def loudness(show: Show, step: float = 0.25) -> np.ndarray:
    rng = np.random.default_rng(len(show.key))
    n = int(show.duration / step)
    t = np.arange(n) * step
    talk = -31 + 3 * np.sin(t / 47) + rng.normal(0, 2.2, n)
    talk[(np.sin(t * 1.9) + np.sin(t * 0.73)) < -0.9] -= 14  # паузы в речи
    for event in show.events:
        a = int(event.at / step)
        shout = int((2 + 3 * event.power) / step)
        talk[a : a + shout] = -14 + 4 * event.power + rng.normal(0, 1, shout)
    return talk


def speech(show: Show, event: Event) -> list[dict]:
    """Слова демо-стримера вокруг события: время от начала эфира, крик приходится на само событие."""
    words = event.speech.split()
    loud = next((i for i, w in enumerate(words) if w.isupper() and len(w) > 1), len(words) * 2 // 3)
    out, t = [], event.at
    for word in reversed(words[:loud]):
        t -= 0.16 + 0.055 * len(word)
        out.insert(0, {"t": t, "d": 0.1 + 0.055 * len(word), "w": word})
    t = event.at
    for word in words[loud:]:
        out.append({"t": t, "d": 0.2 + 0.06 * len(word), "w": word})
        t += 0.3 + 0.06 * len(word)
    return out


# ---------- картинка ----------


def draw_piece(show: Show, start: float, end: float, out: Path, ffmpeg: str = "ffmpeg") -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "sound.wav"
        _sound(show, start, end, wav)
        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{SIZE[0]}x{SIZE[1]}",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            "-i",
            str(wav),
            "-vf",
            f"scale=1280:720:flags=neighbor:{media.TO_709}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            *media.BT709,
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out),
        ]
        # Кадры идут через stdin, поэтому -nostdin здесь не мешает: он отключает только клавиши.
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin and proc.stderr
        try:
            for i in range(int((end - start) * FPS)):
                proc.stdin.write(frame(show, start + i / FPS).tobytes())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        error = proc.stderr.read().decode(errors="replace")
        if proc.wait():
            raise media.MediaError(f"Демо-кусок не собрался: {error[-300:]}")


def _near(show: Show, t: float) -> tuple[Event | None, float]:
    for event in show.events:
        if -1 <= t - event.at < 7:
            return event, t - event.at
    return None, 0.0


def frame(show: Show, t: float) -> Image.Image:
    event, since = _near(show, t)
    game = _game(show, t, event, since).resize(SIZE, Image.NEAREST)
    if event and 0 <= since < 1.1:
        rnd = random.Random(int(t * FPS))
        dx, dy = (int(rnd.uniform(-9, 9) * (1.1 - since)) for _ in range(2))
        game = game.transform(SIZE, Image.AFFINE, (1, 0, dx, 0, 1, dy))
    if event and event.kind != "scare" and 0 <= since < 4:
        _shout(game, {"fail": "УПАЛ", "win": "РЕКОРД"}[event.kind], since)
    if show.ad:
        _ad(game, show.ad, t)
    game.paste(_cam(show, t, event, since), (12, 228))
    ImageDraw.Draw(game).rectangle((11, 227, 172, 348), outline="#f4f1ea", width=2)
    return game


@lru_cache(maxsize=4)
def _back(top: str, bottom: str) -> Image.Image:
    a, b = (np.array([int(c[i : i + 2], 16) for i in (1, 3, 5)], float) for c in (top, bottom))
    k = np.linspace(0, 1, 9).repeat(20)[:180, None]
    rows = (a * (1 - k) + b * k).astype(np.uint8)
    return Image.fromarray(np.repeat(rows[:, None, :], 320, axis=1), "RGB")


def _game(show: Show, t: float, event: Event | None, since: float) -> Image.Image:
    look = show.look
    img = _back(*look["sky"]).copy()
    d = ImageDraw.Draw(img)
    speed = 58
    x = t * speed
    for i in range(-1, 6):
        for depth, height, shade in ((0.18, 74, look["hill"]), (0.4, 44, _dark(look["hill"], 0.8))):
            w = 96
            left = i * w - (x * depth) % w
            top = 140 - height - 14 * math.sin((x * depth // w + i) * 1.7)
            d.polygon([(left, 140), (left + 30, top), (left + 58, top + 6), (left + w, 140)], fill=shade)
    ground = look["ground"]
    d.rectangle((0, 138, 320, 180), fill=ground)
    d.rectangle((0, 138, 320, 142), fill=_dark(ground, 1.35))
    for i in range(-1, 21):
        gx = i * 16 - x % 16
        d.line((gx, 143, gx, 160), fill=_dark(ground, 0.8))
        d.line((gx + 8, 161, gx + 8, 180), fill=_dark(ground, 0.8))
    d.line((0, 160, 320, 160), fill=_dark(ground, 0.8))
    # Препятствия стоят через равные промежутки, герой прыгает ровно над ними.
    gap = 120
    first = int(x // gap)
    for i in range(first, first + 5):
        ox = i * gap - x + 150
        if i % 3 == 1:
            d.polygon(
                [(ox, 138), (ox + 6, 122), (ox + 12, 138), (ox + 18, 122), (ox + 24, 138)],
                fill="#e9e4d8",
                outline="#2a2f33",
            )
        else:
            d.rectangle((ox, 120, ox + 20, 138), fill="#d59a4a", outline="#2a2f33")
            d.line((ox, 120, ox + 20, 138), fill="#2a2f33")
        for c in range(3):
            cx, cy = ox + 52 + c * 14, 104 - 8 * math.sin(c * 1.5)
            wide = abs(math.cos(t * 5 + c)) * 4 + 1
            d.ellipse((cx - wide, cy - 5, cx + wide, cy + 5), fill="#ffd34d", outline="#8a6414")
    phase = ((x + 150 - 150 + 40) % gap) / gap
    lift = 46 * math.sin(math.pi * phase / 0.55) if phase < 0.55 else 0
    if event and event.kind == "fail" and since >= 0:
        lift = max(30 - 90 * since, -60)
    _hero(d, 138, 138 - lift, t, bool(event and since >= 0), event.kind if event else "")
    if event and event.kind == "win" and since >= 0:
        rnd = random.Random(int(event.at))
        for _ in range(70):
            px, py = rnd.uniform(0, 320), rnd.uniform(-50, 40) + rnd.uniform(18, 60) * since
            px += 6 * math.sin(since * 4 + px)
            d.rectangle((px, py, px + 3, py + 4), fill=rnd.choice(["#ffd34d", "#f05a4f", "#ffffff", "#2f8f8a"]))
    if show.key == "ded":
        _torch(img, t)
    if event and event.kind == "scare" and since >= 0:
        _monster(ImageDraw.Draw(img), since, event.power)
    if event and event.kind == "fail" and 0 <= since < 0.16:
        img = Image.blend(img, Image.new("RGB", img.size, "#ffffff"), 0.75)
    d = ImageDraw.Draw(img)
    for i in range(3):
        d.rectangle((8 + i * 12, 8, 16 + i * 12, 14), fill="#f05a4f", outline="#2a2f33")
    d.text(
        (312, 5),
        f"{int(x) % 99_991:05d} м",
        font=_small(),
        fill="#ffffff",
        stroke_width=1,
        stroke_fill="#2a2f33",
        anchor="ra",
    )
    return img


@lru_cache(maxsize=1)
def _small() -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), 11)


@lru_cache(maxsize=4)
def _big(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), size)


def _dark(color: str, k: float) -> str:
    return "#" + "".join(f"{min(int(int(color[i : i + 2], 16) * k), 255):02x}" for i in (1, 3, 5))


def _hero(d: ImageDraw.ImageDraw, x: float, y: float, t: float, hit: bool, kind: str) -> None:
    fur, ink = "#2a2f33", "#f4f1ea"
    step = int(t * 10) % 2
    d.rectangle((x - 10, y - 14, x + 8, y - 4), fill=fur)
    d.rectangle((x + 2, y - 24, x + 16, y - 11), fill=fur)
    d.polygon([(x + 2, y - 23), (x + 4, y - 30), (x + 8, y - 24)], fill=fur)
    d.polygon([(x + 10, y - 24), (x + 14, y - 30), (x + 16, y - 23)], fill=fur)
    d.line((x - 10, y - 12, x - 17, y - 20 - 3 * step), fill=fur, width=3)
    for lx in (-8, 4) if step else (-5, 6):
        d.rectangle((x + lx, y - 5, x + lx + 3, y - 1), fill=fur)
    d.rectangle((x + 10, y - 20, x + 13, y - (15 if hit else 17)), fill="#ffd34d")
    if hit and kind != "win":
        d.rectangle((x + 8, y - 13, x + 14, y - 11), fill=ink)


def _torch(img: Image.Image, t: float) -> None:
    """В подвале темно: видно только круг от фонаря."""
    base = Image.new("L", img.size, 175)
    r = 62 + 3 * math.sin(t * 7)
    ImageDraw.Draw(base).ellipse((150 - r, 104 - r, 150 + r, 104 + r), fill=70)
    ImageDraw.Draw(base).ellipse((150 - r * 0.7, 104 - r * 0.7, 150 + r * 0.7, 104 + r * 0.7), fill=0)
    img.paste(Image.new("RGB", img.size, "#0c1114"), (0, 0), base)


def _monster(d: ImageDraw.ImageDraw, since: float, power: float) -> None:
    if since > 3:
        return
    k = min(since * 5, 1) * (0.7 + 0.5 * power)
    cx, cy = 205, 84
    w, h = 58 * k, 64 * k
    d.ellipse((cx - w, cy - h, cx + w, cy + h), fill="#d9ddd2", outline="#2a2f33", width=2)
    for side in (-1, 1):
        d.ellipse((cx + side * 24 * k - 13 * k, cy - 26 * k, cx + side * 24 * k + 13 * k, cy + 6 * k), fill="#14181b")
        d.ellipse((cx + side * 24 * k - 3, cy - 12 * k, cx + side * 24 * k + 3, cy - 12 * k + 6), fill="#f05a4f")
    d.ellipse((cx - 20 * k, cy + 14 * k, cx + 20 * k, cy + 52 * k), fill="#14181b")


def _shout(img: Image.Image, text: str, since: float) -> None:
    d = ImageDraw.Draw(img)
    size = int(56 + 16 * max(0.3 - since, 0) / 0.3)
    d.text((384, 92), text, font=_big(size), fill="#ffffff", stroke_width=6, stroke_fill="#1c2226", anchor="mm")


def _ad(img: Image.Image, text: str, t: float) -> None:
    x, y, w, h = (round(AD[k] * side) for k, side in zip("xywh", (*SIZE, *SIZE), strict=True))
    d = ImageDraw.Draw(img)
    lit = int(t * 2) % 2
    d.rectangle((x, y, x + w, y + h), fill="#7a1330", outline="#ffd34d" if lit else "#f4f1ea", width=3)
    d.text((x + w / 2, y + 18), text, font=_big(12), fill="#ffd34d", anchor="mm")
    d.text((x + w / 2, y + 37), "бонус новичкам (выдумано)", font=_small(), fill="#f4f1ea", anchor="mm")


def _cam(show: Show, t: float, event: Event | None, since: float) -> Image.Image:
    look = show.look
    img = Image.new("RGB", (160, 120), look["wall"])
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 160, 22), fill=_dark(look["wall"], 0.82))
    for i, color in enumerate(("#f2efe6", "#f05a4f", "#ffd34d", "#2f8f8a", "#f2efe6")):
        d.rectangle((8 + i * 9, 6 + i % 2 * 3, 14 + i * 9, 21), fill=color)
    d.ellipse((126, 6, 150, 30), fill="#ffe6a3")
    d.rectangle((136, 30, 140, 60), fill=_dark(look["wall"], 0.6))
    scream = event is not None and since >= 0 and since < 5
    talk = abs(math.sin(t * 9)) * (0.4 + 0.6 * abs(math.sin(t * 1.7)))
    centers = [80] if look["people"] == 1 else [50, 112]
    for i, cx in enumerate(centers):
        _person(
            d,
            cx,
            t + i * 1.3,
            look,
            i,
            1.0 if scream else talk * (1 if i == int(t / 4) % 2 or len(centers) == 1 else 0.1),
            scream,
        )
    return img


def _person(d: ImageDraw.ImageDraw, cx: float, t: float, look: dict, index: int, mouth: float, scream: bool) -> None:
    skin, hair = look["skin"], look["hair"] if index == 0 else "#a8763e"
    bob = 1.5 * math.sin(t * 1.4) + (3 * math.sin(t * 40) if scream else 0)
    cy = 60 + bob
    ink = "#1c2226"
    d.rounded_rectangle((cx - 34, 92 + bob * 0.3, cx + 34, 140), 14, fill=look["shirt"], outline=ink, width=2)
    if scream:
        for side in (-1, 1):
            hx = cx + side * (40 + 2 * math.sin(t * 30))
            d.line((cx + side * 30, 108, hx, 70), fill=look["shirt"], width=12)
            d.ellipse((hx - 9, 52, hx + 9, 72), fill=skin, outline=ink, width=2)
    d.rectangle((cx - 8, 80 + bob, cx + 8, 96), fill=_dark(skin, 0.85))
    d.rounded_rectangle((cx - 23, cy - 28, cx + 23, cy + 28), 18, fill=skin, outline=ink, width=2)
    d.pieslice((cx - 25, cy - 36, cx + 25, cy + 10), 180, 360, fill=hair, outline=ink, width=2)
    if look.get("beard"):
        d.pieslice((cx - 23, cy - 8, cx + 23, cy + 42), 0, 180, fill=hair, outline=ink, width=2)
    d.arc((cx - 30, cy - 40, cx + 30, cy + 24), 180, 360, fill=ink, width=4)
    for side in (-1, 1):
        d.rounded_rectangle((cx + side * 27 - 5, cy - 12, cx + side * 27 + 5, cy + 10), 3, fill="#f05a4f", outline=ink)
        ex = cx + side * 10
        blink = (t % 3.7) < 0.12 and not scream
        if blink:
            d.line((ex - 4, cy - 2, ex + 4, cy - 2), fill=ink, width=2)
        else:
            r = 6 if scream else 4
            d.ellipse((ex - r, cy - 2 - r, ex + r, cy - 2 + r), fill="#ffffff", outline=ink)
            d.ellipse((ex - 2, cy - 3, ex + 2, cy + 1), fill=ink)
        lift = 7 if scream else 0
        d.line((ex - 6, cy - 12 - lift, ex + 6, cy - 13 - lift), fill=ink, width=3)
    h = 3 + 13 * mouth
    d.ellipse((cx - 5 - 5 * mouth, cy + 9, cx + 5 + 5 * mouth, cy + 9 + h), fill="#7a2630", outline=ink)


# ---------- звук ----------


def _sound(show: Show, start: float, end: float, out: Path, rate: int = 24_000) -> None:
    n = int((end - start) * rate)
    t = start + np.arange(n) / rate
    rng = np.random.default_rng(int(start) + 1)
    notes = np.array([220, 262, 330, 392, 330, 262, 294, 247]) * (0.75 if show.key == "ded" else 1.0)
    tone = notes[(t * 4).astype(int) % len(notes)]
    music = np.sign(np.sin(2 * np.pi * tone * t)) * 0.022 * np.exp(-3 * (t * 4 % 1))
    # «Речь»: пилообразный голос с меняющимся тоном и слогами, слов в нём нет.
    pitch = (105 if show.key == "ded" else 135) * (1 + 0.12 * np.sin(t * 2.1) + 0.06 * np.sin(t * 5.3))
    voice = 2 * ((np.cumsum(pitch) / rate) % 1) - 1
    vowel = np.sin(2 * np.pi * (520 + 240 * np.sin(t * 7.3)) * t)
    gate = np.clip(np.sin(t * 13) * 1.6, 0, 1) * ((np.sin(t * 1.9) + np.sin(t * 0.73)) > -0.9)
    talk = voice * (0.55 + 0.45 * vowel) * gate * 0.13
    shout = np.zeros(n)
    for event in show.events:
        since = t - event.at
        on = (since >= 0) & (since < 2 + 3 * event.power)
        if on.any():
            high = 300 * (1 + 0.25 * np.sin(since * 9)) * (1.25 - np.clip(since, 0, 4) * 0.12)
            scream = 2 * ((np.cumsum(high) / rate) % 1) - 1
            shout += on * scream * (0.6 + 0.4 * np.sin(since * 38)) * 0.42
            shout += (on & (since < 0.5)) * rng.normal(0, 0.35, n) * np.exp(-6 * np.clip(since, 0, 9))
            talk = np.where(on, 0, talk)
    _write_wav(out, music + talk + shout, rate)


def _write_wav(out: Path, data: np.ndarray, rate: int) -> None:
    with wave.open(str(out), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes((np.clip(data, -0.95, 0.95) * 32767).astype("<i2").tobytes())


# ---------- баннер ----------


def draw_banner(out: Path) -> None:
    """Баннер выдуманного магазина, чтобы демо не рекламировало никого настоящего."""
    img = Image.new("RGB", (1200, 240), "#ffd200")
    d = ImageDraw.Draw(img)
    d.polygon([(0, 0), (330, 0), (250, 240), (0, 240)], fill="#14211f")
    d.rounded_rectangle((52, 92, 176, 176), 8, fill="#ffd200")
    d.rectangle((176, 116, 214, 176), fill="#ffd200")
    for cx in (84, 184):
        d.ellipse((cx - 22, 156, cx + 22, 200), fill="#14211f", outline="#ffd200", width=8)
    d.text((370, 62), "ЛУТОВОЗ", font=_big(92), fill="#14211f")
    d.text((374, 168), "привезёт игру за минуту (демо)", font=_big(30), fill="#14211f")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)


def draw_insert(out: Path, ffmpeg: str = "ffmpeg", seconds: float = 6, fps: int = 20) -> None:
    """Видео того же магазина со звуком: играет, пока ролик стоит на паузе."""
    side, rate = 720, 24_000
    n = int(seconds * rate)
    t = np.arange(n) / rate
    notes = np.array([392, 494, 587, 784, 587, 494, 440, 392])
    tune = np.sign(np.sin(2 * np.pi * notes[(t * 4).astype(int) % len(notes)] * t)) * np.exp(-4 * (t * 4 % 1)) * 0.22
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "tune.wav"
        _write_wav(wav, tune, rate)
        size = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{side}x{side}", "-r", str(fps), "-i", "pipe:0"]
        code = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", *media.BT709]
        look = ["-vf", f"scale={media.TO_709}"]
        cmd = [ffmpeg, "-v", "error", "-nostdin", "-y", *size, "-i", str(wav), *look, *code, "-c:a", "aac", "-shortest"]
        frames = b"".join(_insert_frame(i / fps, seconds, side).tobytes() for i in range(int(seconds * fps)))
        done = subprocess.run([*cmd, str(out)], input=frames, capture_output=True)
    if done.returncode:
        raise media.MediaError(f"Демо-вставка не собралась: {done.stderr.decode(errors='replace')[-300:]}")


def _insert_frame(t: float, seconds: float, side: int) -> Image.Image:
    img = Image.new("RGB", (side, side), "#ffd200")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 500, side, side), fill="#14211f")
    for i in range(-1, 8):
        x = i * 120 - (t * 420) % 120
        d.rectangle((x, 604, x + 64, 616), fill="#ffd200")
    x = min(-260 + 620 * t, 210) if t < seconds - 1.2 else 210 + 900 * (t - seconds + 1.2)
    y = 330 + (4 if int(t * 12) % 2 else 0)
    d.rounded_rectangle((x, y, x + 210, y + 150), 10, fill="#14211f")
    d.rectangle((x + 210, y + 50, x + 290, y + 150), fill="#14211f")
    d.rectangle((x + 230, y + 66, x + 276, y + 100), fill="#ffd200")
    for cx in (x + 56, x + 236):
        d.ellipse((cx - 34, y + 118, cx + 34, y + 186), fill="#14211f", outline="#ffd200", width=9)
    d.text((side / 2, 110), "ЛУТОВОЗ", font=_big(108), fill="#14211f", anchor="mm")
    if t > 1.2:
        d.text((side / 2, 216), "уже привёз твою игру", font=_big(38), fill="#14211f", anchor="mm")
    d.text((side / 2, 680), "магазин выдуман для демо", font=_big(24), fill="#ffd200", anchor="mm")
    return img
