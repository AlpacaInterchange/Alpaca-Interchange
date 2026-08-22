@echo off
setlocal enabledelayedexpansion
REM Alpaca Interchange - one-time setup. Finds a real Python, builds a virtual
REM environment, installs dependencies, generates the icon, and creates a
REM desktop shortcut.

cd /d "%~dp0"
title Alpaca Interchange setup
set "PYEXE="

REM 1. The Python launcher. Shipped by the python.org installer and, unlike a
REM    bare "python", never shadowed by the Microsoft Store execution alias.
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PYEXE=py -3"

REM 2. Bare python, but only if it is a real interpreter. The Store stub also
REM    answers to this name and exits non-zero, so the probe filters it out.
if not defined PYEXE (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PYEXE=python"
)

REM 3. Common install locations, for a Python that was installed without
REM    ticking "Add python.exe to PATH".
if not defined PYEXE (
    for %%P in (
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
        "C:\Python313\python.exe"
        "C:\Python312\python.exe"
        "C:\Python311\python.exe"
        "C:\Python310\python.exe"
        "%USERPROFILE%\miniconda3\python.exe"
        "%USERPROFILE%\anaconda3\python.exe"
        "%ProgramData%\miniconda3\python.exe"
        "%ProgramData%\anaconda3\python.exe"
    ) do (
        if not defined PYEXE if exist %%P set "PYEXE=%%P"
    )
)

if not defined PYEXE (
    echo.
    echo   No Python interpreter was found.
    echo.
    echo   Install Python 3.10 or newer from https://www.python.org/downloads/
    echo   and tick "Add python.exe to PATH" on the first screen.
    echo.
    echo   If Python IS already installed, Windows may be intercepting the
    echo   name. Turn off the Store alias here:
    echo     Settings ^> Apps ^> Advanced app settings ^> App execution aliases
    echo   and switch off both "python.exe" and "python3.exe".
    echo.
    echo   Or edit this file and set PYEXE to your interpreter directly.
    echo.
    pause
    exit /b 1
)

echo Using interpreter: %PYEXE%

REM Reject anything older than 3.10. Arithmetic avoids parentheses, which
REM batch would otherwise treat as block delimiters inside the FOR body.
set "PYVER=0"
for /f "tokens=*" %%v in ('%PYEXE% -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])"') do set "PYVER=%%v"
if %PYVER% LSS 310 (
    echo.
    echo   Found Python version code %PYVER%, but 3.10 or newer is required.
    echo.
    pause
    exit /b 1
)

echo Creating virtual environment...
%PYEXE% -m venv .venv
if errorlevel 1 goto :failed
if not exist ".venv\Scripts\python.exe" goto :failed

echo Installing dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install fastapi uvicorn httpx pillow python-multipart
if errorlevel 1 goto :failed

REM Do not claim success without proving the imports actually work.
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, httpx, PIL, multipart" >nul 2>&1
if errorlevel 1 goto :failed

REM The drop folder for character cards, created before first launch so it is
REM there to use. The bundled help card already lives in it.
if not exist "Character Card" mkdir "Character Card"
if not exist "Persona Card" mkdir "Persona Card"

REM Build the browser icon and header mark from logo.png at the app root.
REM Replace that file and rerun this, or just relaunch, to change the artwork.
echo Generating icon...
".venv\Scripts\python.exe" -c "from app import branding; branding.refresh(force=True); print('  ->', branding.find_source() or 'no logo.png found, using the placeholder mark')"

REM A .bat cannot carry its own icon, so the launcher gets a shortcut that can.
echo Creating shortcuts...
set "LNK=%CD%\Alpaca Interchange.lnk"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%LNK%');" ^
  "$s.TargetPath='%CD%\Alpaca Interchange.bat';" ^
  "$s.WorkingDirectory='%CD%';" ^
  "$s.IconLocation='%CD%\web\img\favicon.ico,0';" ^
  "$s.Description='Alpaca Interchange';" ^
  "$s.Save()"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop');" ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Alpaca Interchange.lnk'));" ^
  "$s.TargetPath='%CD%\Alpaca Interchange.bat';" ^
  "$s.WorkingDirectory='%CD%';" ^
  "$s.IconLocation='%CD%\web\img\favicon.ico,0';" ^
  "$s.Description='Alpaca Interchange';" ^
  "$s.Save()"

echo.
echo   Setup complete.
echo   Launch with the "Alpaca Interchange" shortcut here or on your Desktop.
echo.
pause
exit /b 0

:failed
echo.
echo   Setup FAILED. Nothing above this line should say "complete".
echo   Copy the error text above and send it over.
echo.
pause
exit /b 1
