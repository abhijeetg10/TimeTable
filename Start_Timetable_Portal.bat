@echo off
title RIT Centralized University Timetable Portal
cd /d "%~dp0backend"
echo Starting RIT Timetable Management System on http://127.0.0.1:8000/admin ...
start "" http://127.0.0.1:8000/admin
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
