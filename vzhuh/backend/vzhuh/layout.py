"""Как разложить широкий кадр 16:9 на вертикальный экран и куда поставить баннер."""

from __future__ import annotations

from dataclasses import dataclass

from .policy import HEIGHT, PLATFORMS, WIDTH, Rect

LAYOUTS = {"split": "Вебка сверху, игра снизу", "fill": "Игра на весь экран", "blur": "Кадр целиком, фон размыт"}
SPLIT_AT = 0.37  # доля высоты под вебку


@dataclass(frozen=True)
class Slot:
    """Откуда вырезать (доли исходного кадра) и куда положить (пиксели 1080×1920)."""

    src: Rect
    dst: Rect


def _even(value: float) -> int:
    return int(value) // 2 * 2


def crop_to(aspect: float, src: Rect, frame: float, focus: float = 0.5) -> Rect:
    """Самый большой кусок src с нужным соотношением сторон. frame - ширина/высота исходника."""
    have = src.w * frame / src.h
    if have > aspect:
        w = src.h * aspect / frame
        x = min(max(src.x + src.w * focus - w / 2, src.x), src.right - w)
        return Rect(x, src.y, w, src.h)
    h = src.w * frame / aspect
    return Rect(src.x, src.y + (src.h - h) / 2, src.w, h)


def slots(kind: str, frame: float, cam: Rect | None, focus: float = 0.5) -> list[Slot]:
    """Видимые части кадра сверху вниз. Для blur размытый фон рисуется отдельно."""
    whole = Rect(0, 0, 1, 1)
    if kind == "split" and cam:
        top = _even(HEIGHT * SPLIT_AT)
        return [
            Slot(crop_to(WIDTH / top, cam, frame), Rect(0, 0, WIDTH, top)),
            Slot(crop_to(WIDTH / (HEIGHT - top), whole, frame, focus), Rect(0, top, WIDTH, HEIGHT - top)),
        ]
    if kind == "blur":
        h = _even(WIDTH / frame)
        return [Slot(whole, Rect(0, _even((HEIGHT - h) * 0.44), WIDTH, h))]
    return [Slot(crop_to(WIDTH / HEIGHT, whole, frame, focus), Rect(0, 0, WIDTH, HEIGHT))]


def focus_past(cam: Rect | None, kind: str, frame: float) -> float:
    """Сдвигает вырез игры ровно настолько, чтобы вебка в него не попадала второй раз."""
    if not cam or kind == "blur":
        return 0.5
    dst = slots(kind, frame, cam)[-1].dst
    w = crop_to(dst.w / dst.h, Rect(0, 0, 1, 1), frame).w
    middle = (
        min(max(0.5, cam.right + w / 2), 1 - w / 2) if cam.x + cam.w / 2 < 0.5 else max(min(0.5, cam.x - w / 2), w / 2)
    )
    return round(middle, 4)


def face(kind: str, cam: Rect | None, frame: float, focus: float = 0.5) -> Rect | None:
    """Где на готовом ролике лицо стримера: его баннер закрывать не должен."""
    if not cam:
        return None
    parts = slots(kind, frame, cam, focus)
    if kind == "split":
        d = parts[0].dst
        return Rect(d.x + d.w * 0.2, d.y + d.h * 0.08, d.w * 0.6, d.h * 0.76)
    s, d = parts[0].src, parts[0].dst
    left, right = max(cam.x, s.x), min(cam.right, s.right)
    if right <= left:
        return None
    kx, ky = d.w / s.w, d.h / s.h
    return Rect(d.x + (left - s.x) * kx, d.y + (cam.y - s.y) * ky, (right - left) * kx, cam.h * ky)


def place_banner(
    kind: str,
    aspect: float,
    platforms: list[str],
    *,
    cam: Rect | None = None,
    frame: float = 16 / 9,
    focus: float = 0.5,
    least: float = 0,
) -> dict:
    """Лучшее место для баннера: не на лице, не под кнопками и не поверх субтитров.

    least - какую долю ширины требует рекламодатель.
    """
    w = WIDTH * max(0.8, min(least + 0.02, 1) if least else 0)
    h = w / aspect
    limit = HEIGHT * 0.16
    if h > limit and w * limit / h >= WIDTH * least:
        w, h = w * limit / h, limit
    blocked = [r for p in platforms for r in PLATFORMS[p].blocked()]
    who = face(kind, cam, frame, focus)
    subs = subtitles_box(kind, frame)
    parts = slots(kind, frame, cam, focus)
    wanted = {
        "split": [parts[0].dst.bottom - h / 2, parts[0].dst.bottom + 12],
        "blur": [parts[0].dst.y - h - 28, parts[0].dst.bottom + 28],
        "fill": [150, HEIGHT * 0.62],
    }[kind if kind != "split" or cam else "fill"]
    ys = [*wanted, *range(140, HEIGHT - 380 - int(h), 40)]
    x = (WIDTH - w) / 2

    def cost(item: tuple[int, float]) -> float:
        order, y = item
        box = Rect(x, y, w, h)
        hidden = sum(box.overlap(r) for r in blocked)
        return hidden * 6 + (box.overlap(who) * 5 if who else 0) + box.overlap(subs) * 3 + order * 0.004

    y = min(enumerate(ys), key=cost)[1]
    return {"x": round(x / WIDTH, 4), "y": round(y / HEIGHT, 4), "w": round(w / WIDTH, 4), "h": round(h / HEIGHT, 4)}


def place_insert(aspect: float) -> dict:
    """Вставка играет поверх замершего кадра, поэтому стоит крупно и посередине."""
    w, h = 0.9, 0.9 * WIDTH / aspect / HEIGHT
    if h > 0.62:
        w, h = min(w * 0.62 / h, 0.9), 0.62
    return {"x": round((1 - w) / 2, 4), "y": round(max(0.46 - h / 2, 0.08), 4), "w": round(w, 4), "h": round(h, 4)}


def subtitles_box(kind: str, frame: float = 16 / 9) -> Rect:
    """Полоса, которую занимают субтитры."""
    y = subtitles_y(kind, frame)
    return Rect(90, y - 75, WIDTH - 180, 150)


def subtitles_y(kind: str, frame: float = 16 / 9) -> int:
    if kind == "blur":
        part = slots("blur", frame, None)[0].dst
        return int(part.bottom + 250)
    return int(HEIGHT * (0.66 if kind == "split" else 0.7))
