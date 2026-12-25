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

from PIL import Image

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
    banner_mode: str = "overlay"  # overlay - поверх ролика, card - заставкой, insert - ролик замирает
    banner_from: float = HOOK_SECONDS
    banner_video: Path | None = None  # анимация вместо картинки
    insert_at: float = 0
    insert_seconds: float = 0
    insert_sound: bool = False
    label: str = ""
    cover: list[Rect] = field(default_factory=list)  # чужая реклама на стриме, доли исходного кадра

    @property
    def insert(self) -> bool:
        return self.banner_mode == "insert" and self.banner_video is not None and self.insert_seconds > 0

    @property
    def total(self) -> float:
        """Сколько длится готовый ролик вместе со вставкой."""
        return self.duration + (self.insert_seconds if self.insert else 0)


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
    if job.insert:
        job.insert_at = min(max(job.insert_at, 0.5), job.duration - 0.5)
        job.insert_sound = media.probe(job.banner_video, ffprobe).has_audio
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
                    progress(min(int(line[12:]) / 1e6 / job.total, 1))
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
    if job.banner and not job.insert:
        when = banner_window(job)
        if job.banner_video and job.banner_mode == "overlay":
            more, last = _moving(job, last, count, (x, y, w), work, graph, when, job.banner_from)
            inputs, count = inputs + more, count + 2
        else:
            overlay.banner(job.banner, w, job.label, work / "banner.png")
            inputs += ["-loop", "1", "-t", f"{job.duration:.3f}", "-i", "banner.png"]
            graph.append(f"[{count}:v]scale={media.TO_709},format=yuva420p[banner]")
            graph.append(f"[{last}][banner]overlay={x}:{y}:enable='{when}':shortest=0[bannered]")
            last, count = "bannered", count + 1

    if job.hook:
        # Крючок стоит на месте баннера, пока тому ещё не время появиться.
        _, h = overlay.hook(job.hook, 960, work / "hook.png")
        waits = job.banner and job.banner_mode == "overlay"
        top = y if waits else HEIGHT * 0.12 if job.insert or not job.banner else y + 260
        top = min(max(round(top), policy.PLATFORMS[job.platform].ui[0] + 10), HEIGHT - h - 400)
        until = job.banner_from if waits else HOOK_SECONDS
        if job.insert:  # иначе крючок застынет под рекламой
            until = min(until, job.insert_at - 0.1)
        inputs += ["-loop", "1", "-t", f"{job.duration:.3f}", "-i", "hook.png"]
        graph.append(f"[{count}:v]scale={media.TO_709},format=yuva420p[hook]")
        graph.append(f"[{last}][hook]overlay={(WIDTH - 960) // 2}:{top}:enable='lt(t,{until:.2f})'[hooked]")
        last, count = "hooked", count + 1

    ad = None
    if job.insert:
        at = f"{job.insert_at:.3f}"
        graph.append(f"[{last}]fps=source_fps,split=2[head][tail]")
        # Последний кадр перед вставкой держится на экране, пока играет реклама.
        hold = f"tpad=stop_mode=clone:stop_duration={job.insert_seconds:.3f}"
        graph.append(f"[head]trim=end={at},setpts=PTS-STARTPTS,{hold}[still]")
        ad = count
        more, last = _moving(job, "still", count, (x, y, w), work, graph, f"gte(t,{at})", job.insert_at)
        inputs, count = inputs + more, count + 2
        graph.append(f"[tail]trim=start={at},setpts=PTS-STARTPTS[rest]")
        graph.append(f"[{last}][rest]concat=n=2:v=1:a=0[joined]")
        last = "joined"

    graph.append(f"[{last}]format=yuv420p[v]")
    maps = ["-map", "[v]"]
    if sound := _sound(job, info.has_audio, ad):
        graph += sound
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
        f"{job.total:.3f}",
        "-movflags",
        "+faststart",
        "-progress",
        "pipe:1",
        "-nostats",
        str(out.resolve()),
    ]


def _moving(
    job: Job, last: str, count: int, box: tuple[int, int, int], work: Path, graph: list[str], when: str, since: float
) -> tuple[list[str], str]:
    """Видеобаннер и пометка под ним двумя слоями. Анимация, если коротка, идёт по кругу."""
    x, y, w = box
    with Image.open(job.banner) as still:  # кадр из того же видео, пропорции одинаковые
        h = max(round(still.height * w / still.width / 2) * 2, 2)
    overlay.strip(job.label, w, work / "strip.png")
    seconds = job.insert_seconds if job.insert else job.duration
    loop = [] if job.insert else ["-stream_loop", "-1"]
    inputs = [*loop, "-t", f"{seconds:.3f}", "-i", str(job.banner_video.resolve())]
    inputs += ["-loop", "1", "-t", f"{job.total:.3f}", "-i", "strip.png"]
    look = f"scale={w}:{h}:flags=lanczos:{media.TO_709},setpts=PTS-STARTPTS+{since:.3f}/TB,format=yuva420p"
    graph.append(f"[{count}:v]{look}[ad]")
    graph.append(f"[{last}][ad]overlay={x}:{y}:enable='{when}':eof_action=pass[moved]")
    graph.append(f"[{count + 1}:v]scale={media.TO_709},format=yuva420p[strip]")
    graph.append(f"[moved][strip]overlay={x}:{y + h}:enable='{when}':shortest=0:eof_action=pass[marked]")
    return inputs, "marked"


def _covers(job: Job, info: media.Probe, first: str) -> tuple[str, str]:
    """Размывает чужую рекламу до пятна: восемь клеток на длинную сторону, прочитать нечего."""
    chain = ""
    for i, spot in enumerate(job.cover):
        x, y = int(spot.x * info.width) // 2 * 2, int(spot.y * info.height) // 2 * 2
        w = max(min(round(spot.w * info.width), info.width - x) // 2 * 2, 2)
        h = max(min(round(spot.h * info.height), info.height - y) // 2 * 2, 2)
        cell = max(w, h) / 8
        tiny = f"scale={max(round(w / cell), 1)}:{max(round(h / cell), 1)}:flags=area"
        chain += (
            f"{first}split=2[whole{i}][part{i}];[part{i}]crop={w}:{h}:{x}:{y},format=yuv444p,{tiny},"
            f"scale={w}:{h}:flags=bicubic[patch{i}];[whole{i}][patch{i}]overlay={x}:{y}[seen{i}];"
        )
        first = f"[seen{i}]"
    return chain, first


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
    head, source = _covers(job, info, "[0:v]" if info.matrix else f"[0:v]setparams=colorspace={guess}:range=tv,")

    if job.kind == "blur":
        part = parts[0]
        return (
            f"{head}{source}split=2[bg][fg];"
            f"[bg]scale={WIDTH // 4}:{HEIGHT // 4}:force_original_aspect_ratio=increase:{media.TO_709},"
            f"crop={WIDTH // 4}:{HEIGHT // 4},gblur=sigma=14,eq=brightness=-0.12:saturation=0.8,"
            f"scale={WIDTH}:{HEIGHT},setsar=1[soft];"
            f"[fg]{cut(part.src, part.dst)}[sharp];"
            f"[soft][sharp]overlay=0:{int(part.dst.y)}[base]"
        )
    if len(parts) == 2:
        return (
            f"{head}{source}split=2[p0][p1];[p0]{cut(parts[0].src, parts[0].dst)}[top];"
            f"[p1]{cut(parts[1].src, parts[1].dst)}[low];[top][low]vstack[base]"
        )
    return f"{head}{source}{cut(parts[0].src, parts[0].dst)}[base]"


def _sound(job: Job, voice: bool, ad: int | None) -> list[str]:
    """Звук ролика. У вставки он свой, поэтому громкость ей выравнивается отдельно."""
    level = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo"
    fade = f"afade=t=out:st={max(job.total - 0.25, 0):.2f}:d=0.25[a]"
    if not job.insert:
        return [*_voice(job), f"[voice]{level},{fade}"] if voice else []
    if not voice and not job.insert_sound:
        return []

    def silence(seconds: float) -> str:
        return f"anullsrc=r=48000:cl=stereo,atrim=end={seconds:.3f}"

    at, reset = f"{job.insert_at:.3f}", "asetpts=PTS-STARTPTS"
    spoken = [*_voice(job), f"[voice]{level}[spoken]"] if voice else [f"{silence(job.duration)}[spoken]"]
    paid = (
        f"[{ad}:a]{level},apad,atrim=end={job.insert_seconds:.3f}" if job.insert_sound else silence(job.insert_seconds)
    )
    return [
        *spoken,
        "[spoken]asplit=2[before][after]",
        f"[before]atrim=end={at},{reset}[one]",
        f"{paid},{reset}[two]",
        f"[after]atrim=start={at},{reset}[three]",
        f"[one][two][three]concat=n=3:v=0:a=1,{fade}",
    ]


def _voice(job: Job) -> list[str]:
    """Голос стримера, поверх мата писк."""
    bad = [w for w in job.words if speech.is_swear(w.w)] if job.beep else []
    if not bad:
        return ["[0:a]anull[voice]"]
    when = "+".join(f"between(t,{max(w.t - 0.03, 0):.2f},{w.end + 0.03:.2f})" for w in bad)
    return [
        f"[0:a]volume=0:enable='{when}'[clean]",
        f"sine=f=1000:d={job.duration:.3f}:r=48000,volume='if({when},0.35,0)':eval=frame[beep]",
        "[clean][beep]amix=inputs=2:normalize=0:duration=first[voice]",
    ]
