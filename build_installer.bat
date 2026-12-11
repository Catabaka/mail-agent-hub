@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1 %*
if errorlevel 1 (
  echo Installer build failed.
  pause
  exit /b 1
)
echo Installer created in release\.
pause
