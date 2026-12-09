@echo off
setlocal enabledelayedexpansion
REM Alpaca Interchange - setup. Finds a real Python, builds or reuses a virtual
REM environment, installs everything in requirements.txt, generates the icon,
REM and creates the shortcuts.
REM
REM Safe to run again over an existing install: an existing .venv is reused and
REM its packages brought up to date, and nothing under data/, cards/ or any of
REM the content folders is touched.

cd /d "%~dp0"
title Alpaca Interchange setup
set "PYEXE="

REM ------------------------------------------------------------ find Python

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
        "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
        "C:\Python314\python.exe"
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

REM ------------------------------------------------- virtual environment

if exist ".venv\Scripts\python.exe" (
    echo Reusing the existing virtual environment.
) else (
    echo Creating virtual environment...
    %PYEXE% -m venv .venv
    if errorlevel 1 goto :novenv
)
if not exist ".venv\Scripts\python.exe" goto :novenv

set "VPY=.venv\Scripts\python.exe"

REM ------------------------------------------------------- dependencies

echo Updating pip...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check -q

if not exist "requirements.txt" (
    echo.
    echo   requirements.txt is missing. This copy of the download is incomplete.
    echo.
    pause
    exit /b 1
)

echo Installing dependencies from requirements.txt...
REM The exit code is deliberately not checked here. One optional package
REM failing to build must not stop the install, and the import probe below is
REM the honest test of whether anything actually works.
"%VPY%" -m pip install -r requirements.txt --disable-pip-version-check

echo Verifying...
"%VPY%" -c "import fastapi, uvicorn, httpx, PIL, multipart" >nul 2>&1
if errorlevel 1 (
    echo.
    echo   A required package did not install. Scroll up for the pip error.
    echo.
    echo   The usual cause is no internet connection, or a proxy that pip
    echo   cannot reach. Retry with:
    echo     %VPY% -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

REM dukpy embeds Duktape, the JavaScript engine card scripts run inside. It is
REM the one optional dependency: without it lorebooks still work and the
REM Scripts tab says plainly that it cannot run anything.
set "ENGINE=yes"
"%VPY%" -c "import dukpy" >nul 2>&1
if errorlevel 1 set "ENGINE=no"

REM ------------------------------------------------------- content folders

REM Created before first launch so they are there to drop files into. The
REM bundled help card already lives in Character Card.
if not exist "Character Card" mkdir "Character Card"
if not exist "Persona Card"   mkdir "Persona Card"
if not exist "Lore"           mkdir "Lore"
if not exist "Scripts"        mkdir "Scripts"

REM ------------------------------------------------------------- branding

REM Build the browser icon and header mark from AlpacaInterchange.png at the
REM app root. Replace that file and rerun this, or just relaunch, to change it.
echo Generating icon...
"%VPY%" -c "from app import branding; branding.refresh(force=True); print('  ->', branding.find_source() or 'no source image found, using the placeholder mark')"

REM ------------------------------------------------------------ shortcuts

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

REM --------------------------------------------------------------- report

echo.
echo   Setup complete.
if "%ENGINE%"=="no" (
    echo.
    echo   One thing did not install: dukpy, the script engine.
    echo   Lore works. Scripts are listed and editable but will not run.
    echo   Try again later with:
    echo     %VPY% -m pip install dukpy
)
echo.
echo   A local LLM server must be running before replies will generate.
echo   Any of these is found automatically: Ollama, xOllama, llama.cpp,
echo   LM Studio, KoboldCpp, text-generation-webui, vLLM, Jan or GPT4All.
echo   For example, Ollama from https://ollama.com, then:
echo     ollama pull qwen3:8b
echo.
echo   Launch with the "Alpaca Interchange" shortcut here or on your Desktop.
echo.
pause
exit /b 0

:novenv
echo.
echo   The virtual environment could not be created.
echo.
echo   If this is a fresh Python install, the most common cause is that the
echo   venv module was left out. Reinstall Python from python.org with the
echo   default options.
echo.
pause
exit /b 1
