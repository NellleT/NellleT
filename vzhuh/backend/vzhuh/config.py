"""Настройки из окружения и файла .env.

Секреты живут только здесь: в базу и в ответы API они не попадают,
интерфейс видит лишь «подключено / нет ключа».
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
PROJECT = BACKEND.parent


def load_dotenv(path: Path) -> None:
    """Подхватывает .env без сторонних библиотек. Уже заданное окружение важнее."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value:  # пустой ключ сбил бы вход в Claude через ant auth login
            os.environ.setdefault(key.strip(), value)


@dataclass(frozen=True)
class Config:
    data: Path
    demo: bool
    password: str
    public_url: str
    ffmpeg: str
    ffprobe: str
    x264_preset: str
    twitch_id: str
    twitch_secret: str
    youtube_key: str
    google_id: str
    google_secret: str
    tiktok_key: str
    tiktok_secret: str
    telegram_token: str
    telegram_chat: str
    uploadpost_key: str
    uploadpost_user: str
    claude_model: str
    whisper_model: str
    twitch_downloader: str

    @property
    def db(self) -> Path:
        return self.data / ("demo.db" if self.demo else "vzhuh.db")

    @property
    def media(self) -> Path:
        return self.data / ("demo-media" if self.demo else "media")

    def connections(self) -> dict[str, bool]:
        """Что подключено. Только да/нет, без самих ключей."""
        return {
            "twitch": bool(self.twitch_id and self.twitch_secret),
            "twitch_chat": bool(shutil.which(self.twitch_downloader)),
            "youtube_data": bool(self.youtube_key),
            "youtube_upload": bool(self.google_id and self.google_secret),
            "tiktok": bool(self.tiktok_key and self.tiktok_secret),
            "telegram": bool(self.telegram_token and self.telegram_chat),
            "uploadpost": bool(self.uploadpost_key and self.uploadpost_user),
            "claude": bool(self.claude_model),
        }


def load() -> Config:
    load_dotenv(PROJECT / ".env")

    def env(name: str, default: str) -> str:
        # Пустая строка из скопированного .env.example значит «не задано».
        return os.environ.get(name, "").strip() or default

    return Config(
        data=Path(env("VZHUH_DATA", str(PROJECT / "data"))).expanduser().resolve(),
        demo=env("VZHUH_DEMO", "") in ("1", "true", "yes"),
        password=env("VZHUH_PASSWORD", ""),
        public_url=env("VZHUH_PUBLIC_URL", "http://127.0.0.1:8080").rstrip("/"),
        ffmpeg=env("FFMPEG", "ffmpeg"),
        ffprobe=env("FFPROBE", "ffprobe"),
        x264_preset=env("VZHUH_X264_PRESET", "veryfast"),
        twitch_id=env("TWITCH_CLIENT_ID", ""),
        twitch_secret=env("TWITCH_CLIENT_SECRET", ""),
        youtube_key=env("YOUTUBE_API_KEY", ""),
        google_id=env("GOOGLE_CLIENT_ID", ""),
        google_secret=env("GOOGLE_CLIENT_SECRET", ""),
        tiktok_key=env("TIKTOK_CLIENT_KEY", ""),
        tiktok_secret=env("TIKTOK_CLIENT_SECRET", ""),
        telegram_token=env("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat=env("TELEGRAM_CHAT_ID", ""),
        uploadpost_key=env("UPLOADPOST_API_KEY", ""),
        uploadpost_user=env("UPLOADPOST_USER", ""),
        claude_model=env("VZHUH_CLAUDE_MODEL", ""),
        whisper_model=env("VZHUH_WHISPER_MODEL", "small"),
        twitch_downloader=env("TWITCH_DOWNLOADER", "TwitchDownloaderCLI"),
    )
