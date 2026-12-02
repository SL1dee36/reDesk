@echo off
cd /d "%~dp0"
python -m redesk.updater
if errorlevel 1 pause

