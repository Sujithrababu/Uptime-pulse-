#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "⚡ Starting UptimePulse System..."

# 1. Start FastAPI Backend on port 8000
echo "--> Launching Backend (FastAPI on http://127.0.0.1:8000)..."
cd "$DIR/backend"
"$DIR/backend/.venv/bin/uvicorn" main:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

# 2. Start Vite Frontend on port 5173
echo "--> Launching Frontend (Vite on http://localhost:5173)..."
cd "$DIR/frontend"
npx vite --host 0.0.0.0 --port 5173 &
FRONTEND_PID=$!

cleanup() {
    echo ""
    echo "Stopping UptimePulse processes..."
    kill $BACKEND_PID 2>/dev/null || true
    kill $FRONTEND_PID 2>/dev/null || true
    exit 0
}

trap cleanup INT TERM

echo ""
echo "=========================================================="
echo "  ⚡ UptimePulse is running!"
echo "  • Frontend Dashboard:  http://localhost:5173"
echo "  • Backend API Docs:    http://127.0.0.1:8000/docs"
echo "=========================================================="
echo "Press Ctrl+C to stop both servers."

wait
