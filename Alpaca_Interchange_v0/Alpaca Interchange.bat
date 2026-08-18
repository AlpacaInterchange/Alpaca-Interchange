@echo off
REM Alpaca Interchange - launch.
REM Binds to 127.0.0.1 only; nothing is exposed to the network.

cd /d "%~dp0"
title Alpaca Interchange

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo   No virtual environment found. Run install.bat first.
    echo.
    pause
    exit /b 1
)

REM Keep the model resident and the KV cache cheap. Applies to this process
REM tree only; use setx for both to make them permanent.
set OLLAMA_FLASH_ATTENTION=1
set OLLAMA_KV_CACHE_TYPE=q8_0

REM The venv interpreter is invoked directly rather than through activate.bat,
REM which fails quietly when the environment is incomplete.
start "" http://127.0.0.1:8787
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8787

pause
