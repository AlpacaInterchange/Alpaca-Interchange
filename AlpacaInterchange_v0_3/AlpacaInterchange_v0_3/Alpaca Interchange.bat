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

REM The launcher checks the port, picks a free one if it has to, and opens the
REM browser only once the server is actually answering. The browser is
REM deliberately not opened from here: doing that before the server binds is
REM what makes a stale instance look like a broken install.
".venv\Scripts\python.exe" -m app.run

REM Only wait on a failure. A normal exit is the browser tab being closed,
REM and the console window is hidden by then - an unconditional pause would
REM leave the process waiting for a keypress on a window nobody can see.
if errorlevel 1 pause
