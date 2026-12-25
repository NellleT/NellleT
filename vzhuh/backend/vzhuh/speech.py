"""Речь: распознавание, запикивание мата и субтитры пословно."""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from . import policy

SWEAR = re.compile(
    r"^(?:на|по|за|от|отъ|до|вы|пере|о|объ|у|при|про|раз|разъ|рас|под|подъ|съ|въ|изъ|ни|не|а|недо"
    r"|долбо|злое|остое|мозго)*"
    r"(?:ху[йеёяию]\w*|с?пизд\w*|[её]б(?:$|а[нлтш]\w*|л[аяоиу]\w*|у[нт]\w*|и\w*|[её]\w*|н\w*|ыр\w*|о[сн]\w*)"
    r"|бля(?:$|т\w*|д\w*)|муд(?:ак|ач|ил|оз)\w*|сук[аиуе]$|гандон\w*|пид[оа]р\w*|залуп\w*|дроч\w*)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Word:
    """Слово и его время от начала куска, в секундах."""

    t: float
    d: float
    w: str

    @property
    def end(self) -> float:
        return self.t + self.d


def words_from(rows: Iterable[dict]) -> list[Word]:
    return [Word(float(r["t"]), float(r["d"]), str(r["w"])) for r in rows]


def words_to(words: Iterable[Word]) -> list[dict]:
    return [asdict(w) for w in words]


def is_swear(word: str) -> bool:
    return bool(SWEAR.match(re.sub(r"[^а-яёa-z]", "", word.lower())))


def mask(word: str) -> str:
    """Оставляет первую букву, остальные прячет: «б****,»."""
    letters = [i for i, ch in enumerate(word) if ch.isalpha()]
    return "".join("*" if i in letters[1:] else ch for i, ch in enumerate(word))


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache(maxsize=1)
def _model(name: str):
    from faster_whisper import WhisperModel

    return WhisperModel(name, device="auto", compute_type="auto")


def transcribe(video: Path, start: float, duration: float, model: str, ffmpeg: str = "ffmpeg") -> list[Word]:
    """Распознаёт кусок ролика. Время слов отсчитывается от start."""
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        subprocess.run(
            [
                ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-ss",
                f"{start:.2f}",
                "-t",
                f"{duration:.2f}",
                "-i",
                str(video),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                str(wav),
            ],
            check=True,
            capture_output=True,
        )
        segments, _ = _model(model).transcribe(str(wav), language="ru", word_timestamps=True, vad_filter=True)
        return [
            Word(round(w.start, 2), round(max(w.end - w.start, 0.05), 2), w.word.strip())
            for seg in segments
            for w in (seg.words or [])
            if w.word.strip()
        ]


def group(words: Iterable[Word], max_words: int = 3, max_chars: int = 16, pause: float = 0.7) -> list[list[Word]]:
    """Короткие строки: на телефоне длинную никто не успевает прочесть."""
    lines: list[list[Word]] = []
    for word in words:
        line = lines[-1] if lines else None
        if (
            line
            and len(line) < max_words
            and word.t - line[-1].end < pause
            and sum(len(w.w) + 1 for w in line) + len(word.w) <= max_chars
            and not line[-1].w.endswith((".", "!", "?"))
        ):
            line.append(word)
        else:
            lines.append([word])
    return lines


SUB_SIZE = 118
SUB_WIDTH = 880
ASS_SCALE = 0.69

# Строка стиля длинная по формату ASS.
ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, \
Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, \
MarginR, MarginV, Encoding
Style: Sub,Dela Gothic One,118,&H00FFFFFF,&H00FFFFFF,&H00181410,&H00000000,0,0,0,0,100,100,0,0,1,11,0,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass(words: list[Word], y: int, *, beep: bool) -> str:
    """Файл субтитров: строка стоит на месте, произносимое слово жёлтое."""
    from .overlay import font

    # libass считает размер по высоте строки, поэтому ширину меряем тем же шрифтом с поправкой.
    face = font(SUB_SIZE)
    out = [ASS_HEAD.format(w=policy.WIDTH, h=policy.HEIGHT)]
    lines = group(words)
    for i, line in enumerate(lines):
        line_end = line[-1].end + 0.25
        if i + 1 < len(lines):
            line_end = min(line_end, lines[i + 1][0].t)
        wide = face.getlength(" ".join(_clean(w.w, beep) for w in line)) * ASS_SCALE
        shrink = f"\\fs{int(SUB_SIZE * SUB_WIDTH / wide)}" if wide > SUB_WIDTH else ""
        for j, word in enumerate(line):
            end = line[j + 1].t if j + 1 < len(line) else line_end
            if end <= word.t:
                continue
            text = " ".join(
                (r"{\c&H00D2FF&}%s{\c&HFFFFFF&}" if k == j else "%s") % _clean(w.w, beep) for k, w in enumerate(line)
            )
            out.append(
                f"Dialogue: 0,{_time(word.t)},{_time(end)},Sub,,0,0,0,,"
                f"{{\\pos({policy.WIDTH // 2},{y}){shrink}}}{text}\n"
            )
    return "".join(out)


def _clean(word: str, beep: bool) -> str:
    if beep and is_swear(word):
        word = mask(word)
    return word.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").upper()


def _time(seconds: float) -> str:
    cs = max(int(round(seconds * 100)), 0)
    return f"{cs // 360_000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"
