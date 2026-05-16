@echo off

echo ==================================
echo   Starting Services...
echo ==================================

echo Checking for existing services...

for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000 "') do (
    if not "%%a"=="0" taskkill /PID %%a /F >nul 2>&1
)

echo Existing services stopped.

pip install -r requirements.txt -q

start "Backend" cmd /k "python -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload"

timeout /t 3 /nobreak >nul

echo.
echo Services started!
echo   Backend API:  http://localhost:8000
echo   API Docs:     http://localhost:8000/docs
echo   Data Manager: http://localhost:8000/app
echo   Chat Agent:   http://localhost:8000/app/chat.html
echo   Atlas Map:    http://localhost:8000/atlas/histoAtlas.html?file=route_demo

start http://localhost:8000/app/chat.html

pause
