@echo off
chcp 65001 >nul
title Muretto
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set PYTHONUTF8=1
if not exist config.toml (
    echo Prima configurazione di Muretto...
    uv run --no-sync muretto setup
)
echo Apro il pannello di Muretto nel browser. Questa finestra deve restare aperta.
uv run --no-sync muretto panel --start
echo.
echo Il pannello si e' fermato. Se non l'hai fermato tu, leggi qui sopra il motivo.
pause
