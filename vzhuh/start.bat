@echo off
rem First run installs everything, later runs just open the site. Try it without keys: start.bat --demo
rem Russian text lives in docs\windows.txt: cmd.exe can misread non-ASCII batch files.
chcp 65001 >nul
cd /d "%~dp0"
set missing=
for %%p in (python npm ffmpeg ffprobe) do (
  where %%p >nul 2>nul
  if errorlevel 1 (
    echo Not found: %%p
    set missing=1
  )
)
if defined missing goto help
if exist .venv\Scripts\vzhuh.exe goto web
python -c "import sys; sys.exit(sys.version_info[:2] in [(3, n) for n in range(11)])"
if errorlevel 1 goto help
python -m venv --clear .venv
if errorlevel 1 goto help
.venv\Scripts\python.exe -m pip install --quiet -e "backend[download]"
if errorlevel 1 goto help
:web
if exist frontend\dist goto run
pushd frontend
call npm ci --no-fund --no-audit
if errorlevel 1 goto help
call npm run build
if errorlevel 1 goto help
popd
:run
.venv\Scripts\python.exe -m vzhuh %*
pause
exit /b
:help
type "%~dp0docs\windows.txt"
pause
exit /b 1
