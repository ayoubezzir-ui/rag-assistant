@echo off
title Assistant Avocat
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Installation incomplete : le dossier .venv est absent.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m src.web
if errorlevel 1 pause
