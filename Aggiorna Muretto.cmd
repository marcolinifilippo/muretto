@echo off
chcp 65001 >nul
title Aggiornamento di Muretto
set "HERE=%~dp0"
rem The scripts run from a temporary copy: the update replaces the windows folder.
set "TMPS=%TEMP%\muretto-scripts"
if exist "%TMPS%" rmdir /s /q "%TMPS%"
mkdir "%TMPS%"
copy /y "%HERE%windows\*.ps1" "%TMPS%" >nul
rem Drag a .zip file onto this file to update from it, instead of downloading.
if "%~1"=="" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%TMPS%\update.ps1" -Root "%HERE%."
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%TMPS%\update.ps1" -Root "%HERE%." -Zip "%~1"
)
echo.
pause
exit /b
