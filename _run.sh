#!/usr/bin/env bash
# ============================================================================
# Walbert — Run Script
# ============================================================================
# Starts Walbert with the local model server.
#
# Prerequisites:
#   1. Run _install_macos.sh (or _install_linux.sh) first
#   2. llama-server must be running on the configured port
#
# Usage:
#   ./_run.sh              # start Walbert
#   ./_run.sh <port>       # connect to server on specific port
#
# Environment variables:
#   LLAMA_SERVER_PORT  Port the model server listens on (default: 8090)
# ============================================================================

set -euo pipefail

WORKDIR="$(cd "$(dirname "$0")" && pwd)"

PORT="${1:-${LLAMA_SERVER_PORT:-8090}}"

echo "============================================"
echo "  Walbert — Agent Runner"
echo "============================================"
echo ""
echo "  Connecting to model server at localhost:$PORT"
echo ""

# Use venv python if it exists, otherwise fall back to system python
if [[ -f "$WORKDIR/venv/bin/python" ]]; then
    exec "$WORKDIR/venv/bin/python" main.py --port "$PORT" "$@"
else
    exec python main.py --port "$PORT" "$@"
fi
