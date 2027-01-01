@echo off
REM ============================================================================
REM Walbert - Windows Installer (x86_64)
REM ============================================================================
REM Downloads llama.cpp pre-built binaries and the Ministral-3-3B-Instruct-2512
REM model, creates a Python virtual environment, and installs Python dependencies.
REM Walbert manages the llama-server process at runtime.
REM
REM Model: Ministral-3-3B-Instruct-2512 (Q3_K_M quant)
REM Context: 8192 tokens (one-shot, low-mem design) | n_predict: -1 (unlimited)
REM Temp: 0.10 | Top-p: 0.95 | Top-k: 40 | Min-p: 0.05
REM Batch: 512 | Ubatch: 512 | Cache: q4_0
REM
REM Usage:
REM   _install_windows.bat              # download everything
REM ============================================================================

setlocal enabledelayedexpansion

set "WORKDIR=%~dp0"
set "LLAMACPP_DIR=%WORKDIR%instance\llama.cpp"
set "MODEL_DIR=%WORKDIR%instance\models"
set "VENV_DIR=%WORKDIR%venv"
set "TAG=b13041"
set "PORT=8090"

echo [walbert] Downloading llama.cpp and Ministral-3-3B-Instruct-2512 model...

REM Download llama.cpp
if not exist "%LLAMACPP_DIR%\llama-server.exe" (
    set "tmp_dir=%TEMP%\walbert_install"
    mkdir "%tmp_dir%"
    echo [walbert] Downloading llama.cpp...
    curl -fSL -o "%tmp_dir%\llama.zip" "https://github.com/ggml-org/llama.cpp/releases/download/%TAG%/llama-%TAG%-bin-win-cpu-x64.zip" || (
        echo [error] Failed to download llama.cpp
        exit /b 1
    )
    mkdir "%LLAMACPP_DIR%"
    tar -xzf "%tmp_dir%\llama.zip" -C "%tmp_dir%" 2>nul || (
        powershell -Command "Expand-Archive -Path '%tmp_dir%\llama.zip' -DestinationPath '%tmp_dir%' -Force"
    )
    REM Copy the entire extracted directory (binary + all .dll files) to avoid
    REM version mismatch between llama-server and its dependent libraries.
    for /d %%d in ("%tmp_dir%\llama-*") do (
        xcopy /e /y /i "%%d\*" "%LLAMACPP_DIR%\"
        goto :llama_done
    )
    :llama_done
    if not exist "%LLAMACPP_DIR%\llama-server.exe" (
        echo [error] llama-server.exe not found
        rmdir /s /q "%tmp_dir%"
        exit /b 1
    )
    rmdir /s /q "%tmp_dir%"
    echo [walbert] llama.cpp installed.
) else (
    echo [walbert] llama-server already installed.
)

REM Download model
set "model_dir=%MODEL_DIR%\Ministral-3-3B-Instruct-2512"
if not exist "%model_dir%" mkdir "%model_dir%"
set "model_file=Ministral-3-3B-Instruct-2512-Q3_K_M.gguf"
set "model_url=https://huggingface.co/mradermacher/Ministral-3-3B-Instruct-2512-GGUF/resolve/main/%model_file%"
if exist "%model_dir%\%model_file%" (
    echo [walbert] Model already present.
) else (
    echo [walbert] Downloading %model_file%...
    curl -fSL -C - -o "%model_dir%\%model_file%" "%model_url%" || (
        echo [warn] Model download failed
    )
)

REM Create venv and install Python dependencies
if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo [walbert] Creating Python virtual environment...
    python -m venv "%VENV_DIR%"
    echo [walbert] Installing Python dependencies...
    "%VENV_DIR%\Scripts\pip.exe" install -r "%WORKDIR%requirements.txt"
    echo [walbert] Python dependencies installed.
) else (
    echo [walbert] Python virtual environment already exists.
)

REM Write config
if not exist "%WORKDIR%instance" mkdir "%WORKDIR%instance"
echo [walbert] Writing config...
python -c "
import json
config = {
    'model_configs': {'model': {
        'model_path': 'instance/models/Ministral-3-3B-Instruct-2512/Ministral-3-3B-Instruct-2512-Q3_K_M.gguf',
        'context_size': 8192, 'output_tokens': -1,
        'temperature': 0.10, 'top_p': 0.95, 'top_k': 40, 'min_p': 0.05,
        'batch_size': 512, 'ubatch_size': 512,
        'cache_type_k': 'q4_0', 'cache_type_v': 'q4_0',
        'repeat_penalty': 0.0, 'reasoning': 'off', 'reasoning_budget': 0,
        'enable_thinking': False, 'flash_attn': 'on',
        'model_name': 'ministral-3-3b-instruct-2512-q3_k_m',
        'gpu_layers': 999, 'host': '127.0.0.1'
    }},
    'mmproj_path': '',
    'llama_binary_path': 'instance/llama.cpp/llama-server',
    'server_port': 8090, 'server_startup_timeout': 600,
    'log_level': 'INFO',
    'python_execution_timeout': 60, 'bash_execution_timeout': 60,
    'autonomous_operation_timeout': 120,
    'walbert_port': 8091, 'udp_port': 9999,
    'be_presbyterian': True, 'peer_communication_enabled': False,
    'user_input_timeout': 60,
    'database_path': 'instance/walbert.db',
    'max_context_tokens': 8192, 'max_output_tokens': 2048,
    'max_tool_result_length': 10000,
    'custom_endpoint_url': '', 'custom_api_key': '',
    'custom_model_name': '', 'custom_verify_ssl': True,
    'timeout': 7200, 'safe_mode': False,
    'autonomous': {
        'loop_delay': 10, 'max_steps_per_call': 200,
        'idle_exploration': True, 'reflection_interval': 10,
        'temperature': 0.7, 'safe_mode': False,
        'shell_command_whitelist': [], 'shell_command_blacklist': []
    }
}
with open('instance/config.json', 'w') as f:
    json.dump(config, f, indent=2)
print('Config written.')
"

echo.
echo [walbert] Installation complete.
echo   Model: %model_dir%\%model_file%
echo   Server: %LLAMACPP_DIR%\llama-server.exe
echo   Python venv: %VENV_DIR%
echo.
echo Run: %VENV_DIR%\Scripts\python.exe main.py
echo   Or:  activate the venv first, then: python main.py
goto :eof
