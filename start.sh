#!/usr/bin/env bash
# Start MemoryMesh: API on :8000, UI on :5173.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q anthropic fastapi "uvicorn[standard]" pytest httpx; }
[ -d frontend/node_modules ] || (cd frontend && npm install)
(cd backend && ../.venv/bin/uvicorn api:app --port 8000) &
API=$!
trap 'kill $API 2>/dev/null' EXIT
cd frontend && npx vite --port 5173
