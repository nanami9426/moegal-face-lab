@echo off
setlocal
chcp 65001 >nul
call "%~dp0facelab.cmd" regress
set "result=%errorlevel%"
pause
exit /b %result%
