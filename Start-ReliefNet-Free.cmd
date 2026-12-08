@echo off
cd /d "%~dp0"
python run_public.py
if errorlevel 1 pause
