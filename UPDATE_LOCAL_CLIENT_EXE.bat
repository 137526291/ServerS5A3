@echo off
setlocal
cd /d "%~dp0"
python deploy\windows\update_local_client_exe.py
if errorlevel 1 pause
