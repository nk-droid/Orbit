#!/usr/bin/env bash
set -euo pipefail
ORBIT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ORBIT_VISION_DIR="$ORBIT_ROOT/.cache/local-vision"
mkdir -p "$ORBIT_VISION_DIR/models"
chmod 700 "$ORBIT_VISION_DIR"
command -v ollama >/dev/null || { printf 'Install Ollama for macOS first, then run this script again.\n'; exit 1; }
export OLLAMA_HOST=127.0.0.1:11437
export OLLAMA_MODELS="$ORBIT_VISION_DIR/models"
export OLLAMA_NO_CLOUD=1
export OLLAMA_DEBUG=0
export OLLAMA_DEBUG_LOG_REQUESTS=0
export OLLAMA_NOHISTORY=1
export OLLAMA_NUM_PARALLEL=1
export OLLAMA_MAX_LOADED_MODELS=1
export OLLAMA_CONTEXT_LENGTH=4096
export OLLAMA_ORIGINS=http://127.0.0.1:5173,http://localhost:5173
export NO_PROXY=127.0.0.1,localhost
if ! curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:11437/api/version >/dev/null 2>&1; then
    nohup ollama serve > "$ORBIT_VISION_DIR/server.log" 2>&1 < /dev/null &
    printf '%s\n' "$!" > "$ORBIT_VISION_DIR/server.pid"
    for _ in {1..40}; do
        if curl --noproxy '*' -fsS --max-time 1 http://127.0.0.1:11437/api/version >/dev/null 2>&1; then break; fi
        sleep 0.25
    done
fi
curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:11437/api/version >/dev/null
if [[ "${1:-}" == "--download" ]]; then
    ollama pull qwen3-vl:2b
fi
printf 'Orbit local vision: 127.0.0.1:11437 · cloud disabled · model qwen3-vl:2b\n'
printf 'First setup: run ./scripts/run-local-vision.sh --download (about 1.9 GB).\n'
