#!/usr/bin/env bash
# Local start-up for macOS / Linux.  Usage:  ./run_local.sh [gguf|hf]
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
if [ "${1:-gguf}" = "hf" ]; then pip install -q -r requirements-hf.txt; else pip install -q -r requirements-gguf.txt; fi
[ -f .env ] && set -a && source .env && set +a
echo "Open http://localhost:${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
