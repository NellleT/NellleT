"""Всё, что касается ffmpeg и ffprobe вне рендера: длительность, громкость, кадры."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 8000
SILENCE_DB = -70.0


class MediaError(RuntimeError):
    """ffmpeg не справился; текст показывается человеку."""


#: Все готовые ролики в BT.709: иначе жёлтый баннера на телефоне станет другим жёлтым.
BT709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
TO_709 = "out_color_matrix=bt709:out_range=tv"


@dataclass(frozen=True)
class Probe:
    duration: float
    width: int
    height: int
    has_audio: bool
    #: Матрица цвета из файла, пусто - не указана.
    matrix: str = ""


def probe(path: Path, ffprobe: str = "ffprobe") -> Probe:
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height,color_space:stream_side_data=rotation",
        "-of",
        "json",
        str(path),
    ]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise MediaError(f"Файл не читается: {done.stderr.strip()[-300:] or path.name}")
    info = json.loads(done.stdout)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    size = int(video.get("width") or 0), int(video.get("height") or 0)
    # Видео с телефона лежит в файле боком, а ffmpeg отдаёт его уже повёрнутым.
    if any(int(d.get("rotation") or 0) % 180 for d in video.get("side_data_list", [])):
        size = size[::-1]
    matrix = video.get("color_space") or ""
    return Probe(
        duration=float(info.get("format", {}).get("duration") or 0),
        width=size[0],
        height=size[1],
        has_audio=any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
        matrix="" if matrix in ("unknown", "reserved") else matrix,
    )


def loudness(path: Path, step: float = 0.25, ffmpeg: str = "ffmpeg") -> np.ndarray:
    """Громкость в дБ с шагом step секунд. Читает потоком, память не растёт с длиной стрима."""
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]
    size = int(SAMPLE_RATE * step)
    out: list[np.ndarray] = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        assert proc.stdout and proc.stderr
        rest = b""
        while chunk := proc.stdout.read(size * 2 * 512):
            rest += chunk
            whole = len(rest) // (size * 2) * (size * 2)
            if not whole:
                continue
            block = np.frombuffer(rest[:whole], dtype="<i2").astype(np.float32) / 32768
            rest = rest[whole:]
            rms = np.sqrt(np.mean(block.reshape(-1, size) ** 2, axis=1))
            out.append(20 * np.log10(np.maximum(rms, 10 ** (SILENCE_DB / 20))))
        error = proc.stderr.read().decode(errors="replace")
    if proc.returncode and not out:
        raise MediaError(f"Не удалось прочитать звук: {error.strip()[-300:]}")
    return np.concatenate(out) if out else np.empty(0, dtype=np.float32)


def frame(path: Path, at: float, out: Path, *, width: int = 480, ffmpeg: str = "ffmpeg") -> Path:
    """Кадр для карточки момента."""
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-ss",
        f"{max(at, 0):.2f}",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-vf",
        f"scale={width}:-2",
        "-q:v",
        "4",
        str(out),
    ]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode or not out.is_file():
        raise MediaError(f"Не удалось снять кадр: {done.stderr.strip()[-300:]}")
    return out
