@echo off
setlocal
if not exist "%~dp0.venv\Scripts\asclii.exe" (
  echo Installation requise. Lancez install.ps1 depuis le dossier asclii.
  exit /b 1
)
"%~dp0.venv\Scripts\asclii.exe" %*
exit /b %errorlevel%
