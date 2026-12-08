#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "Building web assets…"
( cd web && npm run build --silent )

echo "Starting Orbit on single port :8600"
exec uv run uvicorn backend.app:app --host 0.0.0.0 --port 8600
