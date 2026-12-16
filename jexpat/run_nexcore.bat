@echo off
rem jexpat: NEXCORE 소스 전체 분석(all). 경로를 바꾸려면 아래 SRC, OUT만 고친다.
cd /d "%~dp0"
set "SRC=C:\projects\nexcore90_edu\eclipse-workspace"
set "OUT=C:\Users\ATSAdmin\Desktop\nexcore_out"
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
"%~dp0.venv\Scripts\jexpat.exe" all "%SRC%" -o "%OUT%" --set "fnd.exclude_globs=harness/*,*/harness/*,runtime/*"
if errorlevel 1 (
    echo [ERROR] 분석 중 오류가 났습니다. 위 메시지를 확인하세요.
    pause
    exit /b 1
)
if exist "%OUT%\report.html" start "" "%OUT%\report.html"
echo 완료: %OUT%\report.html
pause
