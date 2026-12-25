#!/bin/sh
# Ставит всё нужное при первом запуске и открывает Вжух. Проба без ключей: ./start.sh --demo
set -e
cd "$(dirname "$0")"
missing=""
for tool in python3 npm ffmpeg ffprobe; do command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"; done
if [ -n "$missing" ]; then
  echo "Не хватает:$missing"
  echo "Mac:           brew install python node ffmpeg"
  echo "Ubuntu/Debian: sudo apt install python3-venv nodejs npm ffmpeg"
  exit 1
fi
if [ ! -x .venv/bin/vzhuh ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Нужен Python 3.11 или новее, а стоит $(python3 --version)"; exit 1; }
  python3 -m venv --clear .venv
  .venv/bin/python -m pip install --quiet -e "backend[download]"
fi
# Интерфейс собирается заново, если после обновления он новее собранного.
if [ ! -d frontend/dist ] || [ -n "$(find frontend/src frontend/package-lock.json -newer frontend/dist | head -n 1)" ]; then
  (cd frontend && npm ci --no-fund --no-audit && npm run build)
fi
exec .venv/bin/python -m vzhuh "$@"
