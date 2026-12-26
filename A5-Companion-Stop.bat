@echo off
setlocal EnableExtensions
chcp 65001 >nul
title A5 Companion - Arret
set "ROOT=%~dp0"
set "WSL_PREFIX="
if defined A5_WSL_DISTRO set "WSL_PREFIX=-d %A5_WSL_DISTRO%"
set "WSL_ROOT="
for /f "usebackq delims=" %%i in (`wsl.exe %WSL_PREFIX% wslpath -a -u "%ROOT%." 2^>nul`) do set "WSL_ROOT=%%i"
if not defined WSL_ROOT (
  echo [erreur] WSL est introuvable.
  pause
  exit /b 1
)
wsl.exe %WSL_PREFIX% -- bash "%WSL_ROOT%scripts/launch_from_windows.sh" --stop %*
if errorlevel 1 pause
endlocal
