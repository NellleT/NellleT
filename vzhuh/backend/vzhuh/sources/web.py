"""Записи Twitch, YouTube, Kick и VK Видео через yt-dlp.

Шестичасовая запись в 1080p60 весит больше 15 ГБ. Чат и звуковая дорожка того же
эфира - сотни мегабайт, поэтому моменты ищутся по ним, а видео качается кусками.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

from .. import media
from ..config import Config
from . import SourceError, StreamInfo

HOSTS = {
    "twitch.tv": "twitch",
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "kick.com": "kick",
    "vkvideo.ru": "vk",
    "vk.com": "vk",
}


def platform_of(url: str) -> str:
    """Определяет площадку. Чужие адреса не пропускает: сервер не должен ходить куда попало."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https"):
        raise SourceError("Нужна полная ссылка, начиная с https://")
    for known, platform in HOSTS.items():
        if host == known or host.endswith("." + known):
            return platform
    raise SourceError("Понимаю ссылки Twitch, YouTube, Kick и VK Видео")


class WebSource:
    def __init__(self, config: Config):
        self.config = config

    def info(self, url: str) -> StreamInfo:
        platform = platform_of(url)
        data = json.loads(self._ytdlp("-J", "--skip-download", "--no-playlist", "--", url))
        if data.get("_type") == "playlist":
            raise SourceError("Это список записей. Дай ссылку на одну запись")
        if data.get("is_live"):
            raise SourceError("Эфир ещё идёт. Включи слежение за каналом, разберу после окончания")
        login = str(data.get("uploader_id") or data.get("channel_id") or data.get("uploader") or "unknown")
        return StreamInfo(
            platform=platform,
            login=login.lstrip("@").lower(),
            name=str(data.get("uploader") or data.get("channel") or login),
            external_id=str(data["id"]).lstrip("v"),
            title=str(data.get("title") or ""),
            duration=float(data.get("duration") or 0),
            url=str(data.get("webpage_url") or url),
            started_at=data.get("release_timestamp") or data.get("timestamp"),
            game=str((data.get("categories") or [""])[0] or ""),
        )

    def chat(self, stream: dict, folder: Path) -> Path | None:
        folder.mkdir(parents=True, exist_ok=True)
        platform = platform_of(stream["url"])
        if platform == "twitch":
            return self._twitch_chat(stream, folder)
        if platform != "youtube":
            return None
        self._ytdlp(
            "--skip-download",
            "--write-subs",
            "--sub-langs",
            "live_chat",
            "-o",
            str(folder / "chat.%(ext)s"),
            "--",
            stream["url"],
        )
        found = sorted(folder.glob("chat*live_chat*.json"))
        return found[0] if found else None

    def _twitch_chat(self, stream: dict, folder: Path) -> Path | None:
        """Чат записи Twitch отдаёт только TwitchDownloaderCLI: yt-dlp его больше не умеет."""
        tool = shutil.which(self.config.twitch_downloader)
        if not tool:
            return None
        out = folder / "chat.json"
        done = subprocess.run(
            [tool, "chatdownload", "--id", str(stream["external_id"]), "-o", str(out), "--collision", "Overwrite"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3600,
        )
        if done.returncode or not out.is_file():
            raise SourceError(f"TwitchDownloader не отдал чат: {done.stderr.strip()[-300:]}")
        return out

    def loudness(self, stream: dict, folder: Path) -> np.ndarray | None:
        folder.mkdir(parents=True, exist_ok=True)
        self._ytdlp(
            "-f", "ba[abr<80]/wa/ba/w", "-o", str(folder / "audio.%(ext)s"), "--force-overwrites", "--", stream["url"]
        )
        found = [p for p in folder.glob("audio.*") if p.suffix != ".part"]
        if not found:
            return None
        try:
            return media.loudness(found[0], ffmpeg=self.config.ffmpeg)
        finally:
            for path in found:
                path.unlink(missing_ok=True)

    def piece(self, stream: dict, start: float, end: float, out: Path) -> tuple[Path, float, float]:
        out.parent.mkdir(parents=True, exist_ok=True)
        self._ytdlp(
            "-f",
            "bv*[height<=1080]+ba/b[height<=1080]/b",
            "--merge-output-format",
            "mp4",
            "--download-sections",
            f"*{start:.2f}-{end:.2f}",
            "--force-keyframes-at-cuts",
            "--force-overwrites",
            "-o",
            str(out),
            "--",
            stream["url"],
        )
        if not out.is_file():
            raise SourceError("Кусок записи не скачался")
        return out, start, end

    def _ytdlp(self, *args: str) -> str:
        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-warnings",
            "--no-progress",
            "--ignore-config",
            "--ffmpeg-location",
            shutil.which(self.config.ffmpeg) or self.config.ffmpeg,
            *args,
        ]
        done = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3 * 3600,
            env={**os.environ, "PYTHONUTF8": "1"},  # иначе на русской Windows ошибки приходят кракозябрами
        )
        if done.returncode:
            text = done.stderr.strip()
            if "No module named" in text:
                raise SourceError("Не установлен yt-dlp: pip install -e .[download]")
            last = next((s for s in reversed(text.splitlines()) if "ERROR" in s), text[-300:])
            raise SourceError(re.sub(r"^ERROR:\s*", "", last)[:300])
        return done.stdout


class FileSource:
    """Запись, которую человек загрузил сам."""

    def __init__(self, config: Config):
        self.config = config

    def info(self, url: str) -> StreamInfo:
        raise SourceError("У загруженного файла нет ссылки")

    def chat(self, stream: dict, folder: Path) -> Path | None:
        return Path(stream["chat_path"]) if stream.get("chat_path") else None

    def loudness(self, stream: dict, folder: Path) -> np.ndarray | None:
        path = Path(stream["video_path"])
        if not media.probe(path, self.config.ffprobe).has_audio:
            return None
        return media.loudness(path, ffmpeg=self.config.ffmpeg)

    def piece(self, stream: dict, start: float, end: float, out: Path) -> tuple[Path, float, float]:
        return Path(stream["video_path"]), 0.0, float(stream["duration"])
