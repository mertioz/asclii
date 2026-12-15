@echo off
setlocal
if not exist "%~dp0.venv\Scripts\asclii.exe" (
  if exist "%LOCALAPPDATA%\Programs\ASCLII\bin\asclii.exe" goto installed
  echo Lancez asclii dans PowerShell ou installez les sources avec .\install.ps1 -LocalOnly.
  exit /b 1
)
"%~dp0.venv\Scripts\asclii.exe" %*
exit /b %errorlevel%
:installed
"%LOCALAPPDATA%\Programs\ASCLII\bin\asclii.exe" %*
exit /b %errorlevel%
