@echo off
rem Double-click, or drop a video on this file.
cd /d "%~dp0"
where pythonw >nul 2>nul || (echo Python was not found. Install it from python.org. & pause & exit /b 1)
start "" pythonw "%~dp0app.py" %*
