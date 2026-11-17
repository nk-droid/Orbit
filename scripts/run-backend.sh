#!/usr/bin/env bash
set -euo pipefail
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ORBIT_ROOT/backend"
exec uv run uvicorn orbit.main:app --host 0.0.0.0 --port 8000 --reload --no-access-log
