@echo off
rem jexpat: JEX 소스 전체 분석(all). 경로를 바꾸려면 아래 SRC, OUT만 고친다.
cd /d "%~dp0"
set "SRC=C:\Users\ATSAdmin\Desktop\소스_백업_20261202"
set "OUT=C:\Users\ATSAdmin\Desktop\jexpat_out"
if not exist "%~dp0.venv\Scripts\jexpat.exe" (
    echo [ERROR] .venv가 없습니다. setup.bat 을 먼저 실행하세요.
    pause
    exit /b 1
)
if not exist "%SRC%" (
    echo [ERROR] 소스 폴더가 없습니다: %SRC%
    pause
    exit /b 1
)
echo 소스: %SRC%
echo 결과: %OUT%
"%~dp0.venv\Scripts\jexpat.exe" all "%SRC%" -o "%OUT%"
if errorlevel 1 (
    echo [ERROR] 분석 중 오류가 났습니다. 위 메시지를 확인하세요.
    pause
    exit /b 1
)
if exist "%OUT%\report.html" start "" "%OUT%\report.html"
echo 완료: %OUT%\report.html
pause
