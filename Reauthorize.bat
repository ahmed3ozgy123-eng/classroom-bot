@echo off
title Google Reauthorization
cd /d "%~dp0"
echo Starting Google Permissions Reauthorization...
.\.venv\Scripts\python.exe reauth.py
pause
