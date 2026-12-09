@echo off
title Nemov Cloud Backup Server
echo Starting Nemov Cloud Backup Server on http://localhost:8000 ...
if exist "..\venv\Scripts\python.exe" (
    ..\venv\Scripts\python.exe -m uvicorn server:app --host 0.0.0.0 --port 8000 --reload
) else (
    python -m uvicorn server:app --host 0.0.0.0 --port 8000 --reload
)
pause