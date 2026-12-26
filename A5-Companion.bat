@echo off
setlocal EnableExtensions
chcp 65001 >nul
title A5 Companion
set "ROOT=%~dp0"
set "WSL_PREFIX="
if defined A5_WSL_DISTRO set "WSL_PREFIX=-d %A5_WSL_DISTRO%"
set "WSL_ROOT="
for /f "usebackq delims=" %%i in (`wsl.exe %WSL_PREFIX% wslpath -a -u "%ROOT%." 2^>nul`) do set "WSL_ROOT=%%i"
if not defined WSL_ROOT (
  echo [erreur] WSL est introuvable ou aucune distribution par defaut n'est configuree.
  echo Installez WSL 2 avec Ubuntu, puis relancez ce fichier.
  pause
  exit /b 1
)
echo [info] Lancement de A5 Companion via WSL (%WSL_ROOT%)...
wsl.exe %WSL_PREFIX% -- bash "%WSL_ROOT%scripts/launch_from_windows.sh" %*
if errorlevel 1 (
  echo.
  echo [erreur] Le lancement a echoue. Lisez le message ci-dessus.
  echo Journal WSL : ~/.cache/a5companion/server-8765.log
  pause
)
endlocal
