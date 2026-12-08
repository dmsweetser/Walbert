#!/usr/bin/env bash
# ============================================================================
# Walbert — macOS Installer (Apple Silicon)
# ============================================================================
# Downloads llama.cpp pre-built binaries and the Ministral 3B Unsloth model,
# creates a Python virtual environment, and installs Python dependencies.
# Walbert manages the llama-server process at runtime.
#
# Model: Ministral-3-3B-Instruct-2512 (Unsloth Q4_K_M quant)
# Context: 4096 tokens | n_predict: 2048
#
# Usage:
#   ./_install_macos.sh              # download everything
# ============================================================================

set -euo pipefail

WORKDIR="$(cd "$(dirname "$0")" && pwd)"
LLAMACPP_DIR="$WORKDIR/instance/llama.cpp"
MODEL_DIR="$WORKDIR/instance/models"
VENV_DIR="$WORKDIR/venv"
TAG="b13041"
PORT="${LLAMA_SERVER_PORT:-8080}"

log()  { printf "\033[1;34m[walbert]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[warn] \033[0m %s\n" "$*"; }
die()  { printf "\033[1;31m[error]\033[0m %s\n" "$*" >&2; exit 1; }

[[ "$(uname -s)" == "Darwin" ]] || die "This script targets macOS."
[[ "$(uname -m)" == "arm64" ]] || die "Apple Silicon (arm64) required."

CURL_EXTRA=()
if [[ "${INSECURE_TLS:-1}" != "0" ]]; then
  CURL_EXTRA+=(-k)
fi

install_llamacpp() {
  if [[ -x "$LLAMACPP_DIR/llama-server" ]]; then
    log "llama-server already installed."
    return 0
  fi
  local url="https://github.com/ggml-org/llama.cpp/releases/download/$TAG/llama-${TAG}-bin-macos-arm64.tar.gz"
  local tmp=$(mktemp -d)
  log "Downloading llama.cpp (tag: $TAG)..."
  if ! curl -fSL ${CURL_EXTRA[@]+"${CURL_EXTRA[@]}"} -o "$tmp/llama.tar.gz" "$url"; then
    die "Failed to download llama.cpp."
  fi
  mkdir -p "$LLAMACPP_DIR"
  tar -xzf "$tmp/llama.tar.gz" -C "$tmp"
  # Copy the entire extracted directory (binary + all .dylib files) to avoid
  # version mismatch between llama-server and its dependent libraries.
  local src_dir=$(find "$tmp" -maxdepth 1 -type d -name "llama-*" | head -1)
  if [[ -n "$src_dir" ]]; then
    cp -a "$src_dir"/. "$LLAMACPP_DIR/"
    xattr -dr com.apple.quarantine "$LLAMACPP_DIR/llama-server" 2>/dev/null || true
  else
    die "llama directory not found in archive."
  fi
  rm -rf "$tmp"
  log "llama.cpp installed."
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
  "$VENV_DIR/bin/pip" install -r "$WORKDIR/requirements.txt"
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
    'walbert_port': 8081,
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