@echo off
cd /d "%~dp0"
.venv\Scripts\python -m uvicorn app:app --app-dir server --host 127.0.0.1 --port 8100
