@echo off
set "EXE=D:\Games\RimWorld\RimWorldWin64.exe"
set "DATA=D:\Rim_worldplayer\runtime\rimworld_data"
if not exist "%EXE%" (
  echo Missing RimWorld exe: %EXE%
  exit /b 1
)
if not exist "%DATA%\rimplayer_session.txt" (
  echo Missing isolated session marker: %DATA%\rimplayer_session.txt
  exit /b 1
)
echo.
echo Do NOT use the desktop/Steam shortcut.
echo That uses your normal save folder:
echo   %USERPROFILE%\AppData\LocalLow\Ludeon Studios\RimWorld by Ludeon Studios
echo That profile does not enable Harmony or RIMAPI.
echo.
echo Close every RimWorld window first, then this script starts:
echo   %EXE%
echo   -savedatafolder=%DATA%
echo.
echo Isolated load menu should show rimplayer_A with Harmony + RIMAPI active.
echo Do not open Mods Config. If that window errors, press Esc and Load Game.
echo Do not use -Verb RunAs. If Windows asks for UAC, RUNASADMIN is still set.
echo.
powershell -NoProfile -Command "Start-Process -FilePath '%EXE%' -ArgumentList '-savedatafolder=%DATA%'"
