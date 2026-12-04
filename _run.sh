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
#   LLAMA_SERVER_PORT  Port the model server listens on (default: 8080)
# ============================================================================

set -euo pipefail

PORT="${1:-${LLAMA_SERVER_PORT:-8080}}"

echo "============================================"
echo "  Walbert — Agent Runner"
echo "============================================"
echo ""
echo "  Connecting to model server at localhost:$PORT"
echo ""

exec python -m walbert --port "$PORT" "$@"
