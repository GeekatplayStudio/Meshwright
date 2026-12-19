@echo off
setlocal
title Meshwright
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo   Meshwright is not installed yet. install.bat does that - it takes
    echo   about ten minutes and keeps everything inside this folder.
    echo.
    echo   Press any key to run install.bat now, or close this window.
    pause >nul
    call "%~dp0install.bat"
    exit /b 1
)

rem The environment records where its Python lives; moving or renaming the
rem Meshwright folder afterwards breaks that, and install.bat repairs it.
".venv\Scripts\python.exe" -c "pass" >nul 2>&1
if errorlevel 1 (
    echo.
    echo   Meshwright's environment does not start any more. That usually means the
    echo   Meshwright folder was moved or renamed after it was installed.
    echo   install.bat repairs it.
    echo.
    echo   Press any key to run install.bat now, or close this window.
    pause >nul
    call "%~dp0install.bat"
    exit /b 1
)

echo ============================================================
echo   Meshwright (TM) Studio
echo   Copyright (c) 2026 Geekatplay Studio
echo.
echo   This window is the activity log. Keep it open while you
echo   work; closing it closes Meshwright.
echo.
echo   Meshwright has no model of its own - open one of your own
echo   files, or click "Load demo model" in the empty viewport.
echo ============================================================
echo.

".venv\Scripts\python.exe" "app.py"
set "CODE=%ERRORLEVEL%"

if not "%CODE%"=="0" (
    echo.
    echo   Meshwright closed with error code %CODE%.
    echo   Read the message above. If it mentions a missing module or
    echo   "DLL load failed", run install.bat again - it checks this computer
    echo   and installs what is missing. Still stuck? See docs\INSTALL.md.
    echo.
    pause
)
exit /b %CODE%
