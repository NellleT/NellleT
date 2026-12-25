"""Сборка вертикального ролика через ffmpeg."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import layout, media, overlay, policy, speech
from .policy import HEIGHT, WIDTH, Rect

HOOK_SECONDS = 3.0


@dataclass
class Job:
    """Всё, что влияет на картинку и звук готового ролика."""

    source: Path
    start: float  # секунды от начала файла source
    duration: float
    platform: str
    kind: str = "blur"
    cam: Rect | None = None
    focus: float = 0.5
    hook: str = ""
    words: list[speech.Word] = field(default_factory=list)
    draw_words: bool = True
    beep: bool = True
    banner: Path | None = None
    banner_box: dict | None = None  # доли экрана: x, y, w
    banner_mode: str = "overlay"
    banner_from: float = HOOK_SECONDS
    label: str = ""


def fingerprint(**parts) -> str:
    """Отпечаток правок: если он изменился, старый файл выпускать нельзя."""
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def banner_window(job: Job) -> str:
    """Когда баннер на экране, выражением ffmpeg."""
    if job.banner_mode == "card":
        end = max(job.duration - policy.YOUTUBE_CARD_START, policy.YOUTUBE_CARD_START)
        return f"lt(t,{policy.YOUTUBE_CARD_START})+gt(t,{end:.2f})"
    return f"gte(t,{job.banner_from:.2f})"


def run(
    job: Job,
    out: Path,
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    preset: str = "veryfast",
    progress: Callable[[float], None] = lambda _: None,
) -> media.Probe:
    info = media.probe(job.source, ffprobe)
    if not info.width:
        raise media.MediaError("В файле нет видео")
    job.duration = min(job.duration, info.duration - job.start)
    if job.duration < 1:
        raise media.MediaError("Момент выходит за границы записи")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vzhuh-") as tmp:
        work = Path(tmp)
        cmd = command(job, info, work, out.with_suffix(".part.mp4"), ffmpeg, preset)
        # Рабочая папка нужна, чтобы путь к субтитрам был простым на любой системе.
        with subprocess.Popen(
            cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace"
        ) as proc:
            assert proc.stdout and proc.stderr
            for line in proc.stdout:
                if line.startswith("out_time_us=") and line[12:].strip().isdigit():
                    progress(min(int(line[12:]) / 1e6 / job.duration, 1))
            error = proc.stderr.read()
        if proc.returncode:
            raise media.MediaError(f"ffmpeg остановился: {error.strip()[-500:]}")
    made = media.probe(out.with_suffix(".part.mp4"), ffprobe)
    if (made.width, made.height) != (WIDTH, HEIGHT):
        raise media.MediaError(f"Получился кадр {made.width}×{made.height}")
    out.with_suffix(".part.mp4").replace(out)
    return made


def command(job: Job, info: media.Probe, work: Path, out: Path, ffmpeg: str, preset: str) -> list[str]:
    inputs = ["-ss", f"{job.start:.3f}", "-t", f"{job.duration:.3f}", "-i", str(job.source.resolve())]
    count = 1
    graph = [_picture(job, info)]
    last = "base"

    if job.words and job.draw_words:
        y = layout.subtitles_y(job.kind, info.width / info.height)
        (work / "subs.ass").write_text(speech.ass(job.words, y, beep=job.beep), encoding="utf-8")
        (work / "fonts").mkdir()
        shutil.copy(overlay.FONT, work / "fonts")
        graph.append(f"[{last}]ass=subs.ass:fontsdir=fonts[subbed]")
        last = "subbed"

    box = job.banner_box or {"x": 0.1, "y": 0.12, "w": 0.8}
    x, y, w = round(box["x"] * WIDTH), round(box["y"] * HEIGHT), round(box["w"] * WIDTH) // 2 * 2
    if job.banner:
        overlay.banner(job.banner, w, job.label, work / "banner.png")
        inputs += ["-loop", "1", "-t", f"{job.duration:.3f}", "-i", "banner.png"]
        graph.append(f"[{count}:v]scale={media.TO_709},format=yuva420p[banner]")
        graph.append(f"[{last}][banner]overlay={x}:{y}:enable='{banner_window(job)}':shortest=0[bannered]")
        last, count = "bannered", count + 1

    if job.hook:
        # Крючок стоит на месте баннера, пока тому ещё не время появиться.
        _, h = overlay.hook(job.hook, 960, work / "hook.png")
        top = y if job.banner_mode == "overlay" or not job.banner else y + 260
        top = min(max(top, policy.PLATFORMS[job.platform].ui[0] + 10), HEIGHT - h - 400)
        until = job.banner_from if job.banner and job.banner_mode == "overlay" else HOOK_SECONDS
        inputs += ["-loop", "1", "-t", f"{job.duration:.3f}", "-i", "hook.png"]
        graph.append(f"[{count}:v]scale={media.TO_709},format=yuva420p[hook]")
        graph.append(f"[{last}][hook]overlay={(WIDTH - 960) // 2}:{top}:enable='lt(t,{until:.2f})'[hooked]")
        last, count = "hooked", count + 1

    graph.append(f"[{last}]format=yuv420p[v]")
    maps = ["-map", "[v]"]
    if info.has_audio:
        graph.append(_sound(job))
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    return [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(graph),
        *maps,
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        "20",
        *media.BT709,
        "-t",
        f"{job.duration:.3f}",
        "-movflags",
        "+faststart",
        "-progress",
        "pipe:1",
        "-nostats",
        str(out.resolve()),
    ]


def _picture(job: Job, info: media.Probe) -> str:
    frame = info.width / info.height
    parts = layout.slots(job.kind, frame, job.cam, job.focus)

    def cut(src: Rect, dst: Rect) -> str:
        w, h = int(src.w * info.width) // 2 * 2, int(src.h * info.height) // 2 * 2
        return (
            f"crop={w}:{h}:{int(src.x * info.width)}:{int(src.y * info.height)},"
            f"scale={int(dst.w)}:{int(dst.h)}:flags=lanczos:{media.TO_709},setsar=1"
        )

    # Матрица в файле не указана - читаем её так же, как это сделал бы проигрыватель.
    guess = "bt709" if info.height >= 720 else "smpte170m"
    source = "[0:v]" if info.matrix else f"[0:v]setparams=colorspace={guess}:range=tv,"

    if job.kind == "blur":
        part = parts[0]
        return (
            f"{source}split=2[bg][fg];"
            f"[bg]scale={WIDTH // 4}:{HEIGHT // 4}:force_original_aspect_ratio=increase:{media.TO_709},"
            f"crop={WIDTH // 4}:{HEIGHT // 4},gblur=sigma=14,eq=brightness=-0.12:saturation=0.8,"
            f"scale={WIDTH}:{HEIGHT},setsar=1[soft];"
            f"[fg]{cut(part.src, part.dst)}[sharp];"
            f"[soft][sharp]overlay=0:{int(part.dst.y)}[base]"
        )
    if len(parts) == 2:
        return (
            f"{source}split=2[p0][p1];[p0]{cut(parts[0].src, parts[0].dst)}[top];"
            f"[p1]{cut(parts[1].src, parts[1].dst)}[low];[top][low]vstack[base]"
        )
    return f"{source}{cut(parts[0].src, parts[0].dst)}[base]"


def _sound(job: Job) -> str:
    fade = max(job.duration - 0.25, 0)
    tail = f"loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st={fade:.2f}:d=0.25[a]"
    bad = [w for w in job.words if speech.is_swear(w.w)] if job.beep else []
    if not bad:
        return f"[0:a]{tail}"
    when = "+".join(f"between(t,{max(w.t - 0.03, 0):.2f},{w.end + 0.03:.2f})" for w in bad)
    return (
        f"[0:a]volume=0:enable='{when}'[clean];"
        f"sine=f=1000:d={job.duration:.3f}:r=48000,volume='if({when},0.35,0)':eval=frame[beep];"
        f"[clean][beep]amix=inputs=2:normalize=0:duration=first,{tail}"
    )
