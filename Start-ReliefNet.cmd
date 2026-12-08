@echo off
cd /d "%~dp0"
set "USE_MOCKS=true"
echo Open http://127.0.0.1:8090 after the server starts.
python -m uvicorn api.main:app --host 127.0.0.1 --port 8090 --no-access-log
if errorlevel 1 pause
