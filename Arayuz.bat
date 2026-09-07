@echo off
cd /d "%~dp0"
where pythonw >nul 2>&1
if errorlevel 1 (
    start "" python -m discordpass arayuz
) else (
    start "" pythonw -m discordpass arayuz
)
