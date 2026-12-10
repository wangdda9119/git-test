@echo off
rem jexpat update: get the latest code with git, then run setup.bat (reinstalls jexpat only).
cd /d "%~dp0"
where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] git not found. Install Git for Windows first.
    pause
    exit /b 1
)
echo Pulling latest code ...
git pull --ff-only
if errorlevel 1 (
    echo [ERROR] git pull failed. If you edited files in this folder, move them out and try again.
    pause
    exit /b 1
)
call "%~dp0setup.bat"
