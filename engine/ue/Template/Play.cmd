@echo off
setlocal
pushd "%~dp0"
if not defined UE_ROOT set "UE_ROOT=D:\UE_5.8"
if not exist "%UE_ROOT%\Engine\Binaries\Win64\UnrealEditor.exe" set "UE_ROOT=%ProgramFiles%\Epic Games\UE_5.8"
if not exist "%UE_ROOT%\Engine\Binaries\Win64\UnrealEditor.exe" (
  echo Unreal Engine 5.8 not found. Set UE_ROOT to the engine installation directory.
  pause
  exit /b 1
)
if not exist "Binaries\Win64\UnrealEditor-AoiLab.dll" call Rebuild.cmd
if not exist "Binaries\Win64\UnrealEditor-AoiLab.dll" exit /b 1
start "Aoi" "%UE_ROOT%\Engine\Binaries\Win64\UnrealEditor.exe" "%CD%\AoiLab.uproject" -game -windowed -ResX=1440 -ResY=900 -d3d11 -NoScreenMessages -NoLiveCoding -ddc=InstalledNoZenLocalFallback -nosplash -nosound -nop4 %*
popd
endlocal
