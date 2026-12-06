@echo off
title WindUP-Board - Powered by RhavaApps
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

set "PYCMD="
where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
  where python >nul 2>nul && set "PYCMD=python"
)
if not defined PYCMD goto nopython

rem Each start (and each Restart from the phone) checks GitHub for updates first.
rem The Restart button exits with code 3; this loop starts it straight back up.
set WINDUP_LOOP=1
set "WB_ARGS="
:run
cls
if exist update.py %PYCMD% update.py
%PYCMD% server.py %WB_ARGS%
if %errorlevel%==3 (
  set "WB_ARGS=--no-browser"
  goto run
)
goto end

:nopython
echo.
echo  Python isn't installed on this PC yet.
echo  1. Go to https://www.python.org/downloads/ and install it
echo  2. On the first install screen, TICK "Add python.exe to PATH"
echo  3. Then double-click "Start WindUP-Board.bat" again
echo.
start "" "https://www.python.org/downloads/"

:end
pause
