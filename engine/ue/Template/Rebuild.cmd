@echo off
setlocal
if not defined UE_ROOT set "UE_ROOT=D:\UE_5.8"
if not exist "%UE_ROOT%\Engine\Build\BatchFiles\Build.bat" set "UE_ROOT=%ProgramFiles%\Epic Games\UE_5.8"
call "%UE_ROOT%\Engine\Build\BatchFiles\Build.bat" AoiLabEditor Win64 Development "-Project=%~dp0AoiLab.uproject" -WaitMutex -NoHotReloadFromIDE -MaxParallelActions=5 -NoUBA
if errorlevel 1 (
  pause
  exit /b 1
)
endlocal
