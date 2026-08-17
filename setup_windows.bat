@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo NeuroThread Community Finder - Setup
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo Python was not found.
  echo Install Python 3.10 or newer, then run this file again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
  if errorlevel 1 (
    echo Could not create the virtual environment.
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"
echo Installing required packages...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Package installation failed.
  pause
  exit /b 1
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
)

echo.
echo Setup complete.
echo.
echo IMPORTANT:
echo 1. A file named .env will open now.
echo 2. Replace PASTE_YOUR_KEY_HERE with your Google Maps Platform API key.
echo 3. Save and close Notepad.
echo 4. Double-click start_windows.bat.
echo.
notepad ".env"
pause
