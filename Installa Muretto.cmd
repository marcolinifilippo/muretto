@echo off
chcp 65001 >nul
title Installazione di Muretto
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\install.ps1" -Root "%~dp0."
echo.
pause
