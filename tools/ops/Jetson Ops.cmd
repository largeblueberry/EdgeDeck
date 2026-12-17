@echo off
rem Double-click to open the Jetson Ops page.
cd /d "%~dp0"
python ops.py web
if errorlevel 1 pause
