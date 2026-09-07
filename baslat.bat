@echo off
setlocal
cd /d "%~dp0"
title discordpass - Discord baglantisi

where python >nul 2>&1
if errorlevel 1 (
    echo Python bulunamadi. python.org adresinden Python 3.10+ kurup
    echo kurulum sirasinda "Add python.exe to PATH" secenegini isaretle.
    echo.
    pause
    exit /b 1
)

python -m discordpass %*

echo.
echo Program sona erdi.
pause
