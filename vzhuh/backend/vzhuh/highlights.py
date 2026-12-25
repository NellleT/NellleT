"""Поиск моментов: где чат взорвался, где стример заорал, где зрители сами нажали «клип».

Каждый сигнал приводится к шкале 0..1, складывается с весом, и на общей кривой
берутся вершины. К каждому моменту прикладываются причины обычными словами:
человек должен понимать, почему ему показывают именно этот кусок.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field

import numpy as np

from . import chat as chat_mod
from .chat import Message

WINDOW = 5  # секунд: за столько люди успевают отреагировать
DEFAULT_LAG = 5  # задержка чата, если её не удалось измерить по звуку
WEIGHTS = {"surge": 0.44, "mood": 0.24, "voice": 0.16, "clips": 0.36, "words": 0.08}
CROWD = 3  # столько людей в чате за WINDOW секунд хватает, чтобы верить ему полностью
VOICE_ALONE = 0.8  # потолок оценки, если чата нет и судить можно только по крику


@dataclass(frozen=True)
class Options:
    count: int = 12
    min_len: float = 24
    max_len: float = 58
    lead: float = 14  # без завязки шутка не работает
    tail: float = 9
    gap: float = 60
    floor: float = 0.4


@dataclass(frozen=True)
class ViewerClip:
    """Клип, который зритель уже нарезал сам."""

    offset: float
    duration: float
    views: int


@dataclass
class Moment:
    peak: float
    start: float
    end: float
    score: float
    reasons: list[dict] = field(default_factory=list)
    quote: str = ""


@dataclass
class Analysis:
    duration: float
    lag: int
    lag_measured: bool
    messages: int
    curve: list[float]
    moments: list[Moment]

    def as_dict(self) -> dict:
        return asdict(self)


def detect(
    messages: Sequence[Message],
    duration: float,
    *,
    loud: np.ndarray | None = None,
    loud_step: float = 0.25,
    clips: Iterable[ViewerClip] = (),
    hot_words: Iterable[str] = (),
    options: Options = Options(),
) -> Analysis:
    n = max(int(math.ceil(duration)), 1)
    clips = [c for c in clips if 0 <= c.offset < duration]
    people = _people(messages, n)
    laugh = _people(messages, n, chat_mod.is_laugh)
    hype = _people(messages, n, chat_mod.is_hype)
    ask = _people(messages, n, chat_mod.is_ask)
    words = _people(messages, n, _mentions(hot_words))
    voice = _voice(loud, loud_step, n)
    lag, measured = _lag(people, voice)

    usual = _usual(people)
    surge = np.clip(np.log2((people + 2) / (usual + 2)) / 3, 0, 1) * np.clip(people / 6, 0, 1)
    mood = np.clip((laugh + 0.7 * hype + 2 * ask) / (1.6 * usual + 5), 0, 1)
    # Чата может не быть совсем, на части записи или у маленького канала: тогда больше решает звук.
    trust = np.clip(_around(people, 300) / CROWD, 0, 1)
    shout = np.clip(voice / 12, 0, 1)
    signals = {
        "surge": _shift(surge, lag),
        "mood": _shift(mood, lag),
        # Без чата щелчок микрофона не отличить от крика, поэтому громкость должна продержаться.
        "voice": trust * shout + (1 - trust) * _around(shout, 2),
        "clips": _clip_track(clips, n),
        "words": _shift(np.clip((words - 2) / 6, 0, 1), lag),
    }
    with_chat = WEIGHTS["surge"] + WEIGHTS["mood"] + (WEIGHTS["voice"] if voice.any() else 0)
    base = trust * with_chat + (1 - trust) * WEIGHTS["voice"] / VOICE_ALONE
    total = _smooth(sum(WEIGHTS[k] * v for k, v in signals.items()) / base)
    total = np.clip(total, 0, 1)

    moments = []
    peaks = _peaks(total, options)
    for i, peak in enumerate(peaks):
        start, end = _bounds(total, peak, duration, loud, loud_step, options)
        if i + 1 < len(peaks):
            end = min(end, max(peaks[i + 1] - 4, start + options.min_len))
        around = slice(max(peak + lag - 3, 0), min(peak + lag + 12, n))
        moments.append(
            Moment(
                peak=float(peak),
                start=start,
                end=min(end, duration),
                score=round(float(total[peak]) * 100, 1),
                reasons=_reasons(people, usual, laugh, ask, words, voice, clips, peak, around),
                quote=chat_mod.top_quote(m for m in messages if around.start <= m.t < around.stop),
            )
        )
    return Analysis(
        duration=duration,
        lag=lag,
        lag_measured=measured,
        messages=len(messages),
        curve=squeeze(total, min(max(n // 4, 600), 8000)),
        moments=moments,
    )


def squeeze(track: np.ndarray, points: int) -> list[float]:
    """Сжимает кривую для экрана, сохраняя вершины."""
    if len(track) <= points:
        return [round(float(v), 3) for v in track]
    edges = np.linspace(0, len(track), points + 1).astype(int)
    return [round(float(track[a : max(b, a + 1)].max()), 3) for a, b in zip(edges, edges[1:])]


def _people(messages: Iterable[Message], n: int, keep: Callable[[str], bool] | None = None) -> np.ndarray:
    """Сколько разных людей писало за последние WINDOW секунд.

    Считаем людей, а не сообщения: один спамер даёт единицу, а не сорок.
    """
    buckets: dict[int, list[str]] = {}
    for msg in messages:
        if 0 <= msg.t < n and (keep is None or keep(msg.text)):
            buckets.setdefault(int(msg.t), []).append(msg.user)
    out = np.zeros(n)
    seen: Counter[str] = Counter()
    for i in range(n):
        seen.update(buckets.get(i, ()))
        for user in buckets.get(i - WINDOW, ()):
            seen[user] -= 1
            if not seen[user]:
                del seen[user]
        out[i] = len(seen)
    return out


def _mentions(words: Iterable[str]) -> Callable[[str], bool]:
    lowered = tuple(w.lower() for w in words if len(w) > 2)
    return lambda text: any(word in text.lower() for word in lowered)


def _usual(track: np.ndarray, half: int = 150, step: int = 10) -> np.ndarray:
    """Обычный уровень вокруг каждой секунды: скользящая медиана."""
    n = len(track)
    centers = np.arange(0, n, step)
    medians = [np.median(track[max(c - half, 0) : c + half + 1]) for c in centers]
    return np.interp(np.arange(n), centers, medians)


def _around(track: np.ndarray, half: int) -> np.ndarray:
    """Среднее по соседним секундам, half с каждой стороны."""
    n = len(track)
    total = np.concatenate([[0.0], np.cumsum(track)])
    a, b = np.clip(np.arange(n) - half, 0, n), np.clip(np.arange(n) + half + 1, 0, n)
    return (total[b] - total[a]) / (b - a)


def _voice(loud: np.ndarray | None, step: float, n: int) -> np.ndarray:
    """На сколько децибел громче обычного, посекундно."""
    if loud is None or not len(loud):
        return np.zeros(n)
    per = max(int(round(1 / step)), 1)
    whole = len(loud) // per * per
    if not whole:
        return np.zeros(n)
    seconds = np.asarray(loud[:whole], dtype=float).reshape(-1, per).max(axis=1)[:n]
    if len(seconds) < n:
        seconds = np.pad(seconds, (0, n - len(seconds)), constant_values=seconds.min())
    return np.clip(seconds - _usual(seconds), 0, 30)


def _lag(people: np.ndarray, voice: np.ndarray, limit: int = 15) -> tuple[int, bool]:
    """На сколько секунд чат отстаёт от звука. Меряем, а не угадываем."""
    if not voice.any() or people.std() == 0 or len(people) < 120:
        return DEFAULT_LAG, False
    a = np.clip(np.diff(people, prepend=people[0]), 0, None)
    b = np.clip(np.diff(voice, prepend=voice[0]), 0, None)
    if a.std() == 0 or b.std() == 0:
        return DEFAULT_LAG, False
    a, b = (a - a.mean()) / a.std(), (b - b.mean()) / b.std()
    fits = [float(np.mean(a[lag:] * b[: len(b) - lag])) for lag in range(1, limit + 1)]
    best = int(np.argmax(fits))
    if fits[best] < 0.1 or fits[best] < 2 * float(np.median(np.abs(fits))):
        return DEFAULT_LAG, False
    return best + 1, True


def _shift(track: np.ndarray, lag: int) -> np.ndarray:
    return np.concatenate([track[lag:], np.zeros(min(lag, len(track)))]) if lag else track


def _smooth(track: np.ndarray) -> np.ndarray:
    kernel = np.array([1, 2, 3, 2, 1]) / 9
    return np.convolve(track, kernel, mode="same") if len(track) >= 5 else track


def _clip_track(clips: Iterable[ViewerClip], n: int) -> np.ndarray:
    out = np.zeros(n)
    for clip in clips:
        # Зритель жмёт «клип» после события, поэтому пик ближе к концу его куска.
        at = clip.offset + clip.duration * 0.65
        weight = math.log10(clip.views + 10) / 3
        x = np.arange(n)
        out += weight * np.exp(-0.5 * ((x - at) / max(clip.duration / 4, 3)) ** 2)
    return 1 - np.exp(-out)


def _peaks(total: np.ndarray, options: Options) -> list[int]:
    floor = max(options.floor, float(np.median(total)) + 0.15)
    taken: list[int] = []
    for i in np.argsort(-total, kind="stable"):
        if total[i] < floor or len(taken) >= options.count:
            break
        if all(abs(int(i) - t) >= options.gap for t in taken):
            taken.append(int(i))
    return sorted(taken)


def _bounds(
    total: np.ndarray, peak: int, duration: float, loud: np.ndarray | None, loud_step: float, options: Options
) -> tuple[float, float]:
    start = peak - options.lead
    end = peak + options.tail
    while end < len(total) and end - start < options.max_len and total[int(end)] > 0.4 * total[peak]:
        end += 1
    if end - start < options.min_len:
        lack = options.min_len - (end - start)
        start, end = start - lack / 3, end + lack * 2 / 3
    start, end = _to_quiet(start, loud, loud_step), _to_quiet(end, loud, loud_step)
    start = max(start, 0.0)
    end = min(max(end, start + options.min_len), start + options.max_len, duration)
    return round(max(min(start, end - options.min_len), 0.0), 2), round(end, 2)


def _to_quiet(at: float, loud: np.ndarray | None, step: float, reach: float = 2.5) -> float:
    """Двигает границу в ближайшую паузу, чтобы не резать слово пополам."""
    if loud is None or not len(loud):
        return at
    a, b = int((at - reach) / step), int((at + reach) / step)
    a, b = max(a, 0), min(b, len(loud))
    if b - a < 2:
        return at
    return (a + int(np.argmin(loud[a:b])) + 0.5) * step


def _reasons(people, usual, laugh, ask, words, voice, clips, peak, around) -> list[dict]:
    out = []
    top = around.start + int(np.argmax(people[around])) if people[around].size else peak
    ratio = (people[top] + 1) / (usual[top] + 1)
    if ratio >= 1.8 and people[top] >= 4:
        out.append({"kind": "surge", "text": f"Чат ускорился {times(ratio)}", "value": round(float(ratio), 1)})
    if (count := int(laugh[around].max(initial=0))) >= 3:
        out.append({"kind": "laugh", "text": f"Смеются {count} чел. за {WINDOW} секунд", "value": count})
    near = [c for c in clips if c.offset - 8 <= peak <= c.offset + c.duration + 8]
    if near:
        views = sum(c.views for c in near)
        out.append(
            {
                "kind": "clips",
                "value": len(near),
                "text": f"Зрители сами нарезали {len(near)} шт., " + f"{views:,} просмотров".replace(",", " "),
                "views": views,
            }
        )
    if (count := int(ask[around].max(initial=0))) >= 2:
        out.append({"kind": "ask", "text": f"Просят клип: {count} чел.", "value": count})
    db = float(voice[max(peak - 4, 0) : peak + 5].max(initial=0))
    if db >= 6:
        out.append({"kind": "voice", "text": f"Крик: на {db:.0f} дБ громче обычного", "value": round(db)})
    if (count := int(words[around].max(initial=0))) >= 3:
        out.append({"kind": "words", "text": f"Обсуждают тему из трендов: {count} чел.", "value": count})
    return out


def times(value: float) -> str:
    """2.84 → «в 2,8 раза», 12 → «в 12 раз»."""
    shown = f"{value:.1f}".removesuffix(".0") if value < 10 else f"{value:.0f}"
    if "." in shown:
        return f"в {shown.replace('.', ',')} раза"
    few = int(shown) % 10 in (2, 3, 4) and int(shown) % 100 not in (12, 13, 14)
    return f"в {shown} {'раза' if few else 'раз'}"
