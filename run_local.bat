@echo off
REM Local start-up for Windows.  Usage: run_local.bat [gguf|hf]
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment...
  python -m venv .venv || (echo Python was not found. Install Python 3.11 or 3.12 from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul 2>&1
pip install -r requirements.txt || (echo Installing the base requirements failed. & pause & exit /b 1)
if "%1"=="hf" (
  pip install -r requirements-hf.txt || (echo Installing the Hugging Face backend failed. & pause & exit /b 1)
) else (
  pip install -r requirements-gguf.txt || (echo Installing llama-cpp-python failed. Use Python 3.10-3.12 - see README Troubleshooting. & pause & exit /b 1)
)
if not exist models\current (echo.& echo No model installed yet. Run:  python scripts\pull_model.py --from-dir "C:\path\to\your-model.gguf" & echo Starting in demo mode...& set BACKEND=mock)
echo.
echo Open  http://localhost:8000   in your browser  (Ctrl+C to stop)
uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
