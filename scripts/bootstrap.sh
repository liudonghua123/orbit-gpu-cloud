#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v uv >/dev/null || { echo "uv is required: pip install uv"; exit 1; }
command -v npm >/dev/null || { echo "npm is required"; exit 1; }

echo "[1/2] Python dependencies (uv)"
uv sync --quiet

echo "[2/2] Web dependencies (npm)"
cd web && npm install --no-audit --no-fund --silent

echo "Bootstrap complete."
echo "  make dev   -> backend :8600 + web :5173"
echo "  make start -> single port :8600 (builds web first)"
