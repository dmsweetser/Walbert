#!/usr/bin/env bash
# ============================================================================
# Walbert — Android Installer (Termux / aarch64)
# ============================================================================
# Downloads pre-built llama.cpp release and the Ministral 3B Unsloth model,
# creates a Python virtual environment, and installs Python dependencies.
# Walbert manages the llama-server process at runtime.
#
# Model: Ministral-3-3B-Instruct-2512 (Unsloth Q4_K_M quant)
# Context: 4096 tokens | n_predict: 2048
# GPU: Vulkan (if available), otherwise CPU
#
# Usage:
#   ./_install_android.sh              # download everything
#
# PREREQUISITES:
#   1. Install Termux from F-Droid (NOT Play Store)
#   2. pkg update && pkg install python git curl tar
# ============================================================================

set -euo pipefail

WORKDIR="$(cd "$(dirname "$0")" && pwd)"
LLAMACPP_DIR="$WORKDIR/instance/llama.cpp"
MODEL_DIR="$WORKDIR/instance/models"
VENV_DIR="$WORKDIR/venv"
TAG="b13041"
PORT="${LLAMA_SERVER_PORT:-8090}"

log()  { printf "\033[1;34m[walbert]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[warn] \033[0m %s\n" "$*"; }
die()  { printf "\033[1;31m[error]\033[0m %s\n" "$*" >&2; exit 1; }

[[ "$(uname -s)" == "Linux" ]] || die "This script targets Android (Termux/Linux)."
[[ "$(uname -m)" == "aarch64" ]] || warn "This script targets aarch64; x86_64 may not work well."

CURL_EXTRA=()
if [[ "${INSECURE_TLS:-1}" != "0" ]]; then
  CURL_EXTRA+=(-k)
fi

install_llamacpp() {
  if [[ -x "$LLAMACPP_DIR/llama-server" ]]; then
    log "llama-server already installed."
    return 0
  fi
  local url="https://github.com/ggml-org/llama.cpp/releases/download/$TAG/llama-${TAG}-bin-android-arm64.tar.gz"
  local tmp=$(mktemp -d)
  log "Downloading llama.cpp (tag: $TAG, arch: arm64)..."
  if ! curl -fSL ${CURL_EXTRA[@]+"${CURL_EXTRA[@]}"} -o "$tmp/llama.tar.gz" "$url"; then
    die "Failed to download llama.cpp from $url"
  fi
  mkdir -p "$LLAMACPP_DIR"
  tar -xzf "$tmp/llama.tar.gz" -C "$tmp"
  local found=$(find "$tmp" -name "llama-server" -type f 2>/dev/null | head -1)
  if [[ -n "$found" ]]; then
    cp "$found" "$LLAMACPP_DIR/llama-server"
  else
    die "llama-server binary not found in archive."
  fi
  chmod +x "$LLAMACPP_DIR/llama-server"
  rm -rf "$tmp"
  log "llama-server installed."
}

download_model() {
  local file="Ministral-3-3B-Instruct-2512-Q4_K_M.gguf"
  local url="https://huggingface.co/unsloth/Ministral-3-3B-Instruct-2512-GGUF/resolve/main/$file"
  mkdir -p "$MODEL_DIR"
  local path="$MODEL_DIR/$file"
  if [[ -s "$path" ]]; then
    log "Model already present: $file"
    return 0
  fi
  log "Downloading $file (~1.4 GB)..."
  if ! curl -fSL -C - ${CURL_EXTRA[@]+"${CURL_EXTRA[@]}"} -o "$path" "$url"; then
    warn "Model download failed."
    return 1
  fi
  log "Model downloaded: $(du -sh "$path" | cut -f1)"
}

install_venv() {
  if [[ -f "$VENV_DIR/bin/python" ]]; then
    log "Python virtual environment already exists."
    return 0
  fi
  log "Creating Python virtual environment..."
  python3 -m venv "$VENV_DIR"
  log "Installing Python dependencies..."
  "$VENV_DIR/bin/pip" install -r "$WORKDIR/requirements_android.txt"
  log "Python dependencies installed."
}

write_config() {
  mkdir -p "$WORKDIR/instance"
  python3 -c "
import json
config = {
    'model_configs': {
        'model': {
            'model_path': 'instance/models/Ministral-3-3B-Instruct-2512-Q4_K_M.gguf',
            'context_size': 4096,
            'output_tokens': 2048,
            'temperature': 0.3,
            'top_p': 0.9,
            'top_k': 20,
            'min_p': 0.05
        }
    },
    'llama_binary_path': 'instance/llama.cpp/llama-server',
    'server_port': $PORT,
    'server_startup_timeout': 60,
    'log_level': 'INFO',
    'python_execution_timeout': 60,
    'bash_execution_timeout': 60,
    'autonomous_operation_timeout': 120,
    'walbert_port': 8091,
    'udp_port': 9999,
    'be_presbyterian': True,
    'peer_communication_enabled': False,
    'user_input_timeout': 60,
    'database_path': 'instance/walbert.db',
    'max_context_tokens': 0,
    'max_output_tokens': 0,
    'max_tool_result_length': 10000,
    'max_steps': 50,
    'custom_endpoint_url': '',
    'custom_api_key': '',
    'custom_model_name': '',
    'custom_verify_ssl': True,
    'timeout': 7200
}
with open('$WORKDIR/instance/config.json', 'w') as f:
    json.dump(config, f, indent=2)
print('Config written.')
"
}

install_llamacpp
download_model
install_venv
write_config
log ""
log "Installation complete."
log "  Model: $MODEL_DIR/Ministral-3-3B-Instruct-2512-Q4_K_M.gguf"
log "  Server: $LLAMACPP_DIR/llama-server"
log "  Python venv: $VENV_DIR"
log ""
log "Run: source $VENV_DIR/bin/activate && python main.py"
log "  Or:  $VENV_DIR/bin/python main.py"