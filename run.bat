@echo off
title Smart EVM
cd /d "%~dp0"
echo.
echo  ===== Smart EVM - starting =====
where py >nul 2>nul
if errorlevel 1 (
  echo  Python was not found. Install Python 3.10+ from python.org and tick "Add python.exe to PATH".
  pause & exit /b 1
)
if not exist "backend\.venv\Scripts\python.exe" (
  echo  [1/4] Creating virtual environment...
  py -3 -m venv backend\.venv || (echo Failed to create venv & pause & exit /b 1)
)
call "backend\.venv\Scripts\activate.bat"
if not exist "backend\.venv\installed.flag" (
  echo  [2/4] Installing packages ^(needs internet, a few minutes^)...
  python -m pip install --upgrade pip >nul
  pip install -r backend\requirements.txt || (echo Package install failed & pause & exit /b 1)
  echo ok> "backend\.venv\installed.flag"
)
if not exist "backend\.env" copy "backend\.env.example" "backend\.env" >nul
echo  [3/4] Checking face models...
python backend\download_models.py
echo  [4/4] Starting server. Browser opens in a moment.
start "" cmd /c "timeout /t 3 >nul & start http://localhost:5000"
cd backend
python app.py
pause
