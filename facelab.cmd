@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Please run setup.cmd first.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -B -X utf8 "%~dp0launch.py" %*
exit /b %errorlevel%
