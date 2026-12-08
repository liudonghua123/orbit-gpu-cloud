#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p data
uv run uvicorn backend.app:app --host 0.0.0.0 --port 8600 --reload &
BACKEND_PID=$!
( cd web && npm run dev ) &
WEB_PID=$!

cleanup() { kill "$BACKEND_PID" "$WEB_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

echo "Orbit control plane : http://127.0.0.1:8600"
echo "Orbit web UI        : http://127.0.0.1:5173"
echo "API docs            : http://127.0.0.1:8600/api/docs"
wait
