@echo off
setlocal
title Meshwright (TM) Studio Installer - Geekatplay Studio
cd /d "%~dp0"

rem Find PowerShell. The full path is used first because a broken PATH is one of
rem the reasons an installation fails in the first place. ("where" cannot test a
rem full path - it calls that an invalid pattern - so "if exist" does it.)
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS="
if not defined PS for /f "delims=" %%W in ('where powershell.exe 2^>nul') do if not defined PS set "PS=%%W"
if not defined PS for /f "delims=" %%W in ('where pwsh.exe 2^>nul') do if not defined PS set "PS=%%W"
if not defined PS (
    echo.
    echo   [ERROR] Windows PowerShell was not found on this computer.
    echo   Meshwright needs it to install. Please repair Windows or install
    echo   PowerShell from https://aka.ms/powershell
    echo.
    pause
    exit /b 1
)

rem Files extracted from a downloaded ZIP are marked "blocked" by Windows.
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -Path '%~dp0*.ps1','%~dp0scripts\*.ps1' -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>&1

"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "CODE=%ERRORLEVEL%"

if not "%CODE%"=="0" (
    echo.
    echo   Installation did not finish. The details are in:
    echo     %~dp0install-log.txt
    echo.
    echo   The message above says what to do. Fixed it? Just run install.bat again.
    echo   Step-by-step help: docs\INSTALL.md in this folder, or
    echo     https://github.com/GeekatplayStudio/Meshwright/blob/main/docs/INSTALL.md
    echo.
    echo   Options, for when the help says to use one:
    echo     install.bat -Check          report what this computer has, change nothing
    echo     install.bat -Recreate       build the environment again from scratch
    echo     install.bat -SystemPython   use a Python already installed on this computer
    echo     install.bat -NoOptional     install only the required packages
    echo.
)
pause
exit /b %CODE%
