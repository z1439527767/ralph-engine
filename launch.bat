@echo off
REM Ralph Engine — Double-click to start
REM UTF-8: prevent UnicodeEncodeError on CJK/emoji in console output
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch.ps1" %*
pause
