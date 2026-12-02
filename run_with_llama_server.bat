@echo off
REM Windows: runs the official llama.cpp llama-server (works on older CPUs, no compiler needed) plus the chat app.
REM One-time setup:   powershell -ExecutionPolicy Bypass -File scripts\get_llama_server.ps1
cd /d "%~dp0"
if not exist llama-server\llama-server.exe (
  echo llama-server is not installed yet. Run this once, then start this file again:
  echo    powershell -ExecutionPolicy Bypass -File scripts\get_llama_server.ps1
  pause & exit /b 1
)
set "GGUF="
for %%f in (models\current\*.gguf) do set "GGUF=%%f"
if "%GGUF%"=="" (
  echo No .gguf file in models\current. Install one first:
  echo    python scripts\pull_model.py --from-dir "C:\path\to\your-model.gguf"
  pause & exit /b 1
)
echo Starting llama-server with %GGUF% ...
start "llama-server (leave this window open)" llama-server\llama-server.exe -m "%GGUF%" --host 127.0.0.1 --port 8081 -c 2560
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || (echo Python was not found. Install Python 3.11 or 3.12 from python.org & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
pip install -r requirements.txt || (echo Installing requirements failed. & pause & exit /b 1)
set BACKEND=llamaserver
set LLAMA_SERVER_URL=http://127.0.0.1:8081
echo.
echo Open  http://localhost:8000   in your browser  (the page shows "loading the model..." for a short while)
uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
