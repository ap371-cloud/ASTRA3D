@echo off
rem Double-click launcher for ASTRA3D Studio. Keeps no console window open.
setlocal
set "PYTHON=%LOCALAPPDATA%\ASTRA3D\venv\Scripts\pythonw.exe"
if not exist "%PYTHON%" set "PYTHON=%LOCALAPPDATA%\ASTRA3D\venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Backend venv missing: "%LOCALAPPDATA%\ASTRA3D\venv"
  echo Run setup.ps1 in this folder first.
  pause
  exit /b 1
)
start "" "%PYTHON%" "%~dp0studio\astra3d_studio.py"
