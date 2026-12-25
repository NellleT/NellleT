"""Запуск: python -m vzhuh, для пробы без ключей: python -m vzhuh --demo."""

from __future__ import annotations

import argparse
import dataclasses
import logging
import shutil
import sys

import uvicorn

from .api import WEB, create_app
from .config import load

LOCAL = ("127.0.0.1", "localhost", "::1")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        # На нерусской Windows вывод в файл или в чужое окно не знает кириллицы и уронил бы запуск.
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = argparse.ArgumentParser(prog="vzhuh", description="Вжух: нарезка стримов в вертикальные клипы")
    args.add_argument("--demo", action="store_true", help="выдуманные эфиры и цифры, ключи не нужны")
    args.add_argument("--host", default="127.0.0.1")
    args.add_argument("--port", type=int, default=8080)
    given = args.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load()
    if given.demo:
        config = dataclasses.replace(config, demo=True)
    for tool in (config.ffmpeg, config.ffprobe):
        if not shutil.which(tool):
            sys.exit(f"Не нашёл {tool}. Поставь ffmpeg: https://ffmpeg.org/download.html")
    if given.host not in LOCAL and not config.password:
        sys.exit("Сайт будет виден из сети, а пароля нет. Задай VZHUH_PASSWORD в .env")
    if not WEB.is_dir():
        logging.warning("Интерфейс не собран: cd frontend && npm install && npm run build")
    print(f"\n  Вжух открыт: http://{given.host}:{given.port}\n")
    uvicorn.run(create_app(config), host=given.host, port=given.port, log_level="warning")


if __name__ == "__main__":
    main()
