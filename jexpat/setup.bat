@echo off
rem jexpat setup: make .venv if missing, install packages that are missing, reinstall jexpat, keep the window open.
rem .venv is inside this folder but ignored by git, so "git pull" keeps it.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Python not found. Install Python 3.9+ and check "Add to PATH".
        pause
        exit /b 1
    )
) else (
    echo [1/3] .venv already exists.
)

echo [2/3] Activating .venv ...
call ".venv\Scripts\activate.bat"

echo [3/3] Installing jexpat ...
rem Packages already installed are skipped. Only jexpat itself is reinstalled.
if exist "wheelhouse" (
    pip install -q --no-index --find-links wheelhouse -r requirements.txt || goto fail
    pip install -q --no-index --no-build-isolation --no-deps --force-reinstall . || goto fail
) else (
    pip install -q -r requirements.txt || goto fail
    pip install -q --no-deps --force-reinstall . || goto fail
)

echo.
jexpat --version
jexpat stages
echo.
echo Ready. Example:  jexpat all "D:\src\your-code" -o "D:\jexpat_out"
cmd /k
exit /b 0

:fail
echo [ERROR] Install failed. See the messages above.
pause
exit /b 1
