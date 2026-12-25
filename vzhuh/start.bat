@echo off
chcp 65001 >nul
rem Первый запуск ставит всё нужное, потом просто открывает Вжух. Проба без ключей: start.bat --demo
cd /d "%~dp0"
for %%t in (python npm ffmpeg ffprobe) do where %%t >nul 2>nul || goto missing
if not exist .venv\Scripts\vzhuh.exe (
  python -c "import sys; sys.exit(sys.version_info < (3, 11))" || goto missing
  python -m venv --clear .venv || goto failed
  .venv\Scripts\python -m pip install --quiet -e "backend[download]" || goto failed
)
if not exist frontend\dist (
  pushd frontend
  call npm ci --no-fund --no-audit || goto failed
  call npm run build || goto failed
  popd
)
.venv\Scripts\python -m vzhuh %*
pause
exit /b
:missing
echo Не хватает Python 3.11 или новее, Node.js или ffmpeg. Поставь их и открой это окно заново:
echo   winget install Python.Python.3.12
echo   winget install OpenJS.NodeJS.LTS
echo   winget install Gyan.FFmpeg
pause
exit /b 1
:failed
echo Установка не прошла. Что именно сломалось, написано выше.
pause
exit /b 1
