@echo off
REM Ralph Engine — Double-click to start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch.ps1" %*
pause
