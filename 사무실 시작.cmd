@echo off
setlocal
cd /d "%~dp0office"
py -3.13 office.py --open
if errorlevel 1 pause
