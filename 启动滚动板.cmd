@echo off
cd /d "%~dp0"
python -X utf8 -B desktop.py
if errorlevel 1 pause
