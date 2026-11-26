@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
python deploy\windows\backup_and_update_dnfexe_pvf.py %*
set "code=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %code%
