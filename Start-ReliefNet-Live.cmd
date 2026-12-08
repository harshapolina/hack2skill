@echo off
cd /d "%~dp0"
if not exist ".env" (
  echo Create .env from .env.example and configure your Google project first.
  pause
  exit /b 1
)
set "USE_MOCKS=false"
echo Open http://127.0.0.1:8090 for the workspace on this PC.
echo Use the deployed HTTPS URL for driver phones.
python -m uvicorn api.main:app --env-file .env --host 127.0.0.1 --port 8090 --no-access-log
if errorlevel 1 pause
