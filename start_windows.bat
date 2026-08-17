@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo First-time setup is required.
  echo Run setup_windows.bat first.
  echo.
  pause
  exit /b 1
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo.
  echo Created .env.
  echo Paste your Google Maps Platform API key into .env, then run this file again.
  notepad ".env"
  pause
  exit /b 1
)

call ".venv\Scripts\activate.bat"
echo.
echo NeuroThread Community Finder is starting...
echo Open http://127.0.0.1:8000 in your browser.
echo Press Ctrl+C here to stop the server.
echo.
python -m uvicorn app:app --host 127.0.0.1 --port 8000
