@echo off
setlocal
pushd "%~dp0"
if not defined VCVARS set "VCVARS=C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat"
call "%VCVARS%"
if errorlevel 1 exit /b 1
if not defined AOI_TEST_CACHE set "AOI_TEST_CACHE=%TEMP%\FaceLab\test"
if not exist "%AOI_TEST_CACHE%" mkdir "%AOI_TEST_CACHE%"
set TEMP=%AOI_TEST_CACHE%
set TMP=%TEMP%
cl /nologo /EHsc /std:c++20 /W4 /WX /I"..\..\Plugins\AoiFace\Source\AoiFace\Public" morph_mix.cpp /Fo:"%TEMP%\mix.obj" /Fe:"%TEMP%\mix.exe"
if errorlevel 1 exit /b 1
"%TEMP%\mix.exe"
if errorlevel 1 exit /b 1
popd
