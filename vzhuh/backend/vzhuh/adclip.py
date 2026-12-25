"""Видеобаннер: анимация с прозрачным фоном или вставка со звуком.

Магазины раздают баннеры не картинками, а роликами: .mov с альфа-каналом, .webm, .gif. Часто это
целый вертикальный экран, где сам баннер занимает узкую полосу. Здесь прозрачные поля срезаются,
а ролик переводится в один понятный формат, чтобы дальше с ним работали как с картинкой.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .media import BT709, TO_709
from .overlay import OverlayError
from .policy import WIDTH

MAX_BYTES = 400 * 1024 * 1024
LONGEST = 60
LOOKS = 4  # сколько раз в секунду проверять, что видно на прозрачном видео


@dataclass(frozen=True)
class AdClip:
    seconds: float
    sound: bool
    size: tuple[int, int]


def accept(upload: Path, movie: Path, picture: Path, preview: Path, *, ffmpeg: str, ffprobe: str) -> AdClip:
    """Проверяет загруженное видео и готовит из него ролик для сборки, кадр и копию для браузера."""
    if upload.stat().st_size > MAX_BYTES:
        raise OverlayError("Видеобаннер больше 400 МБ")
    info = _look(upload, ffprobe)
    if not 0.4 <= info["seconds"] <= LONGEST:
        raise OverlayError(f"Видеобаннер должен длиться до {LONGEST} секунд, а этот {info['seconds']:.0f}")
    source = [*info["decoder"], "-i", str(upload)]
    box, best = _visible(source, info, ffmpeg)
    if box[2] < 300 or box[3] < 40:
        raise OverlayError(f"Баннер слишком мелкий: {box[2]}×{box[3]}, нужно хотя бы 300×40")
    movie.parent.mkdir(parents=True, exist_ok=True)
    cut = "crop={2}:{3}:{0}:{1}".format(*box)
    size = f"scale='min({WIDTH},iw)':-2:flags=lanczos:{TO_709}"
    sound = ["-map", "0:a:0", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"] if info["sound"] else []
    prores = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", *BT709]
    _run([ffmpeg, *source, "-map", "0:v:0", "-vf", f"{cut},{size},setsar=1", *prores, *sound, str(movie)])
    small = f"scale='min({WIDTH // 2},iw)':-2,format=yuva420p"
    vp9 = ["-c:v", "libvpx-vp9", "-b:v", "1200k", "-deadline", "realtime", "-cpu-used", "6", "-auto-alt-ref", "0"]
    audio = ["-c:a", "libopus", "-b:a", "64k"] if info["sound"] else []
    _run([ffmpeg, "-i", str(movie), "-vf", small, *vp9, *audio, str(preview)])
    _run([ffmpeg, "-ss", f"{best:.2f}", "-i", str(movie), "-frames:v", "1", "-pix_fmt", "rgba", str(picture)])
    made = _look(movie, ffprobe)
    return AdClip(round(made["seconds"], 2), info["sound"], (made["w"], made["h"]))


def _look(path: Path, ffprobe: str) -> dict:
    fields = "format=duration:stream=codec_type,codec_name,pix_fmt,width,height:stream_tags=alpha_mode"
    cmd = [ffprobe, "-v", "error", "-show_entries", fields, "-of", "json", str(path)]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    streams = json.loads(done.stdout or "{}").get("streams", []) if not done.returncode else []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video or not video.get("width"):
        raise OverlayError("Это не картинка и не видео, или файл повреждён")
    tags = {k.lower(): v for k, v in (video.get("tags") or {}).items()}
    # Обычный декодер VP8 и VP9 прозрачность молча выбрасывает.
    decoder = {"vp9": "libvpx-vp9", "vp8": "libvpx"}.get(video.get("codec_name", ""))
    seconds = json.loads(done.stdout)["format"].get("duration") or 0
    return {
        "w": int(video["width"]),
        "h": int(video["height"]),
        "seconds": float(seconds),
        "sound": any(s.get("codec_type") == "audio" for s in streams),
        "decoder": ["-c:v", decoder] if decoder and tags.get("alpha_mode") == "1" else [],
    }


def _visible(source: list[str], info: dict, ffmpeg: str) -> tuple[tuple[int, int, int, int], float]:
    """Прямоугольник, в котором хоть что-то видно за всё видео, и секунда, с которой взять кадр."""
    w = min(info["w"], 360) // 2 * 2
    h = max(round(info["h"] * w / info["w"] / 2) * 2, 2)
    look = f"fps={LOOKS},format=rgba,alphaextract,scale={w}:{h}:flags=area,format=gray"
    raw = _run([ffmpeg, *source, "-map", "0:v:0", "-vf", look, "-f", "rawvideo", "-"])
    seen = np.frombuffer(raw[: len(raw) // (w * h) * w * h], np.uint8).reshape(-1, h, w) > 12
    if not seen.any():
        raise OverlayError("На видеобаннере ничего не видно: он целиком прозрачный")
    shape = seen.any(axis=0)
    rows, cols = np.flatnonzero(shape.any(axis=1)), np.flatnonzero(shape.any(axis=0))
    kx, ky = info["w"] / w, info["h"] / h
    left, top = int(cols[0] * kx) // 2 * 2, int(rows[0] * ky) // 2 * 2
    right, bottom = min(int((cols[-1] + 1) * kx + 1), info["w"]), min(int((rows[-1] + 1) * ky + 1), info["h"])
    share = seen.mean(axis=(1, 2))
    whole = np.flatnonzero(share >= share.max() * 0.98)  # в начале и в конце баннер обычно ещё выезжает
    best = float(whole[len(whole) // 2]) / LOOKS
    return (left, top, (right - left) // 2 * 2, (bottom - top) // 2 * 2), min(best, max(info["seconds"] - 0.2, 0))


def _run(cmd: list[str]) -> bytes:
    done = subprocess.run([cmd[0], "-v", "error", "-nostdin", "-y", *cmd[1:]], capture_output=True)
    if done.returncode:
        raise OverlayError(f"Видеобаннер не читается: {done.stderr.decode('utf-8', 'replace').strip()[-200:]}")
    return done.stdout
