@echo off
chcp 65001 >nul
title Muretto
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set PYTHONUTF8=1
rem Same libraries as the install script (windows\common.ps1): after an update from 1.0.2,
rem whose script did not know the panel, this brings in what the panel needs. Quick when up to date.
uv sync --locked --quiet --extra radio --extra conversation --extra dashboard --extra panel
if errorlevel 1 echo Non riesco ad aggiornare le librerie: provo ad avviare lo stesso.
if not exist config.toml (
    echo Prima configurazione di Muretto...
    uv run --no-sync muretto setup
)
echo Apro il pannello di Muretto nel browser. Questa finestra deve restare aperta.
uv run --no-sync muretto panel --start
set "MURETTO_EXIT=%errorlevel%"
echo.
if "%MURETTO_EXIT%"=="75" goto idle
echo Il pannello si e' fermato. Se non l'hai fermato tu, leggi qui sopra il motivo.
goto end
:idle
echo Muretto si e' spento da solo: non arrivava telemetria dal gioco da troppo tempo.
echo Per cambiare il tempo, o per non spegnerlo mai (0), apri il pannello e cerca
echo idle_shutdown_min nella sezione Sistema.
:end
pause
