@echo off
title Classroom Bot - Fast Runner
cd /d "%~dp0"
echo Starting Classroom Bot in Fast Mode...
.\.venv\Scripts\python.exe run_bot.py
pause
