"""Картинки поверх видео: баннер с пометкой и крючок первых секунд."""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from .policy import WIDTH

FONT = Path(__file__).parent / "assets" / "fonts" / "DelaGothicOne.ttf"
MAX_BYTES = 8 * 1024 * 1024
BAR = 34  # высота полоски с пометкой о рекламе
FORMATS = {"PNG", "JPEG", "WEBP"}
Image.MAX_IMAGE_PIXELS = 40_000_000


class OverlayError(ValueError):
    """Картинка не подходит; текст показывается человеку."""


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), size)


def drawable(text: str) -> str:
    """Только то, что есть в шрифте роликов: эмодзи и редкие знаки вышли бы пустыми рамками."""
    face = font(40)
    blank = bytes(face.getmask("\uffff"))
    clean = "".join(
        c
        for c in text.replace("₽", " руб.")
        if c.isspace() or (ord(c) > 31 and bytes(face.getmask(c)) not in (blank, b""))
    )
    return " ".join(clean.split())


def is_picture(path: Path) -> bool:
    """Неподвижная картинка: остальное пробуем открыть как видео."""
    try:
        with Image.open(path) as img:
            return img.format in FORMATS and getattr(img, "n_frames", 1) == 1
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return False


def accept_banner(data_path: Path, out: Path) -> tuple[int, int]:
    """Проверяет загруженный баннер и пересохраняет его в PNG без лишних метаданных."""
    if data_path.stat().st_size > MAX_BYTES:
        raise OverlayError("Баннер больше 8 МБ")
    try:
        with Image.open(data_path) as img:
            if img.format not in FORMATS:
                raise OverlayError("Нужен PNG, JPG или WebP")
            img = img.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise OverlayError("Это не картинка или файл повреждён") from exc
    if img.width < 300 or img.height < 40:
        raise OverlayError(f"Баннер слишком мелкий: {img.width}×{img.height}, нужно хотя бы 300×40")
    img.thumbnail((WIDTH * 2, WIDTH * 2))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG")
    return img.size


def banner(path: Path, width: int, label: str, out: Path) -> tuple[int, int]:
    """Баннер нужной ширины, под ним мелкая пометка «Реклама» с данными рекламодателя."""
    with Image.open(path) as src:
        img = src.convert("RGBA")
    img = img.resize((width, max(round(img.height * width / img.width), 1)), Image.LANCZOS)
    if label:
        full = Image.new("RGBA", (width, img.height + BAR), (16, 20, 24, 0))
        full.paste(img, (0, 0))
        full.paste(_strip(label, width), (0, img.height))
        img = full
    img.save(out, "PNG")
    return img.size


def strip(label: str, width: int, out: Path) -> None:
    """Одна пометка, без баннера: для видео она кладётся отдельным слоем."""
    _strip(label, width).save(out, "PNG")


def _strip(label: str, width: int) -> Image.Image:
    face = font(20)
    img = Image.new("RGBA", (width, BAR), (16, 20, 24, 215))
    text = _ellipsis(label, face, width - 24)
    ImageDraw.Draw(img).text((12, BAR / 2), text, font=face, fill=(255, 255, 255, 235), anchor="lm")
    return img


def hook(text: str, width: int, out: Path, *, max_lines: int = 3) -> tuple[int, int]:
    """Крючок: чёрные буквы на белых полосках, каждая строка на своей."""
    size = 76
    while True:
        face = font(size)
        lines = _wrap(text.strip().upper(), face, width - 56)
        if (len(lines) <= max_lines and all(face.getlength(s) <= width - 56 for s in lines)) or size <= 34:
            break
        size -= 4
    lines = [_ellipsis(line, face, width - 56) for line in lines[:max_lines]]
    step = round(size * 1.42)
    img = Image.new("RGBA", (width, step * len(lines) + 4), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        w = face.getlength(line) + 52
        x, y = (width - w) / 2, i * step
        draw.rectangle((x, y, x + w, y + step + 1), fill=(255, 255, 255, 255))
        draw.text((width / 2, y + step / 2), line, font=face, fill=(16, 20, 24, 255), anchor="mm")
    img.save(out, "PNG")
    return img.size


def _wrap(text: str, face: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Переносит так, чтобы строки были похожей длины, а предлоги не висели в конце."""
    words = re.sub(r"(?<!\S)(\S{1,2}) (?=\S)", "\\1\u00a0", text).split(" ")

    def fill(limit: float) -> list[str]:
        lines: list[str] = []
        for word in words:
            if lines and face.getlength(f"{lines[-1]} {word}") <= limit:
                lines[-1] += f" {word}"
            else:
                lines.append(word)
        return lines

    best = fill(width)
    limit = width
    while limit > width * 0.4 and len(tighter := fill(limit)) == len(best):
        best = tighter
        limit -= width * 0.04
    return best


def _ellipsis(text: str, face: ImageFont.FreeTypeFont, width: float) -> str:
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"
