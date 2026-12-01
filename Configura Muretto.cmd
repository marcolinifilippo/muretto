@echo off
chcp 65001 >nul
title Configurazione di Muretto
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set PYTHONUTF8=1
uv run --no-sync muretto setup
echo.
pause
