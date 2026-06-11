@echo off
setlocal
cd /d "%~dp0"

echo Starting WeChat AI Reply...
echo.

if not exist ".venv\Scripts\python.exe" (
    echo First run detected. Installing dependencies...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
    if errorlevel 1 (
        echo.
        echo Setup failed. Please check the error above.
        pause
        exit /b 1
    )
)

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Created .env. Please fill DEEPSEEK_API_KEY, then run start.bat again.
    notepad ".env"
    pause
    exit /b 0
)

start "" "http://127.0.0.1:8876/"
powershell -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0run.ps1" -Send
