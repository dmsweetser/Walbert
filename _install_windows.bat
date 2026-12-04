@echo off
REM ============================================================================
REM Walbert — Windows Installer (x86_64)
REM ============================================================================
REM Downloads pre-built llama.cpp release, downloads the requested Gemma model(s),
REM and starts llama-server in the foreground.
REM
REM GPU: CUDA (NVIDIA) if available, otherwise CPU-only
REM
REM Models:
REM   gemma4_small  — Gemma-4-E4B-it (Q4_K_M, 128K ctx)
REM   gemma4        — Gemma-4-26B-A4B-it (Q4_K_M, 256K ctx, MTP)
REM
REM Usage:
REM   _install_windows.bat              # interactive menu
REM   _install_windows.bat gemma4       # start Gemma-4-26B-A4B-it
REM   _install_windows.bat gemma4_small # start Gemma-4-E4B-it
REM   _install_windows.bat all          # download all models (don't start)
REM ============================================================================

setlocal enabledelayedexpansion

REM ---------------------------------------------------------------------------
REM Configuration
REM ---------------------------------------------------------------------------
set "WORKDIR=%~dp0"
set "LLAMACPP_DIR=%WORKDIR%llama.cpp-bin"
set "MODEL_BASE_DIR=%WORKDIR%models"
set "LLAMACPP_TAG=b12387"
set "UNIFIED_PORT=8080"

REM ---------------------------------------------------------------------------
REM Model keys
REM ---------------------------------------------------------------------------
set "MODEL_KEYS=gemma4 gemma4_small"

REM ---------------------------------------------------------------------------
REM Model attribute lookup functions (batch-compatible)
REM ---------------------------------------------------------------------------
:ModelName
    if "%~1"=="gemma4" echo Gemma-4-26B-A4B & goto :eof
    if "%~1"=="gemma4_small" echo Gemma-4-E4B-it & goto :eof
    goto :eof

:ModelFile
    if "%~1"=="gemma4" echo gemma-4-26B-A4B-it-UD-Q4_K_M.gguf & goto :eof
    if "%~1"=="gemma4_small" echo gemma-4-E4B-it-Q4_K_M.gguf & goto :eof
    goto :eof

:ModelMmprojFile
    if "%~1"=="gemma4" echo mmproj-F32.gguf & goto :eof
    if "%~1"=="gemma4_small" echo mmproj-F16.gguf & goto :eof
    goto :eof

:ModelUrl
    if "%~1"=="gemma4" echo https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/resolve/main/gemma-4-26B-A4B-it-UD-Q4_K_M.gguf?download=true & goto :eof
    if "%~1"=="gemma4_small" echo https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF/resolve/main/gemma-4-E4B-it-Q4_K_M.gguf?download=true & goto :eof
    goto :eof

:ModelMmprojUrl
    if "%~1"=="gemma4" echo https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/resolve/main/mmproj-F32.gguf?download=true & goto :eof
    if "%~1"=="gemma4_small" echo https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF/resolve/main/mmproj-F16.gguf?download=true & goto :eof
    goto :eof

:ModelMtpFile
    if "%~1"=="gemma4" echo mtp-gemma-4-26B-A4B-it.gguf & goto :eof
    if "%~1"=="gemma4_small" echo & goto :eof
    goto :eof

:ModelMtpUrl
    if "%~1"=="gemma4" echo https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/resolve/main/mtp-gemma-4-26B-A4B-it.gguf?download=true & goto :eof
    if "%~1"=="gemma4_small" echo & goto :eof
    goto :eof

:ModelContext
    if "%~1"=="gemma4" echo 262144 & goto :eof
    if "%~1"=="gemma4_small" echo 131072 & goto :eof
    goto :eof

:ModelNpredict
    if "%~1"=="gemma4" echo -1 & goto :eof
    if "%~1"=="gemma4_small" echo -1 & goto :eof
    goto :eof

:ModelCacheTypeK
    if "%~1"=="gemma4" echo q8_0 & goto :eof
    if "%~1"=="gemma4_small" echo q4_0 & goto :eof
    goto :eof

:ModelCacheTypeV
    if "%~1"=="gemma4" echo q8_0 & goto :eof
    if "%~1"=="gemma4_small" echo q4_0 & goto :eof
    goto :eof

:ModelBatchSize
    if "%~1"=="gemma4" echo 1024 & goto :eof
    if "%~1"=="gemma4_small" echo 256 & goto :eof
    goto :eof

:ModelUBatchSize
    if "%~1"=="gemma4" echo 1024 & goto :eof
    if "%~1"=="gemma4_small" echo 256 & goto :eof
    goto :eof

:ModelTemp
    if "%~1"=="gemma4" echo 0.7 & goto :eof
    if "%~1"=="gemma4_small" echo 0.7 & goto :eof
    goto :eof

:ModelTopP
    if "%~1"=="gemma4" echo 0.9 & goto :eof
    if "%~1"=="gemma4_small" echo 0.8 & goto :eof
    goto :eof

:ModelTopK
    if "%~1"=="gemma4" echo 50 & goto :eof
    if "%~1"=="gemma4_small" echo 25 & goto :eof
    goto :eof

REM ---------------------------------------------------------------------------
REM Helpers
REM ---------------------------------------------------------------------------
:Log
    echo [llama_server] %*
    goto :eof

:Warn
    echo [warn] %*
    goto :eof

:Die
    echo [error] %* >&2
    exit /b 1

:ResolveKey
    set "raw=%~1"
    for %%k in (%MODEL_KEYS%) do (
        if "%%k"=="%raw%" (
            echo %%k
            goto :eof
        )
    )
    goto :eof

REM ---------------------------------------------------------------------------
REM Check for curl
REM ---------------------------------------------------------------------------
where curl >nul 2>&1 || goto :install_fail

REM ---------------------------------------------------------------------------
REM Download + install pre-built llama.cpp
REM ---------------------------------------------------------------------------
:InstallLlamacpp
    if exist "%LLAMACPP_DIR%\llama-server.exe" (
        call :Log "llama-server already installed."
        goto :eof
    )

    set "tag=%LLAMACPP_TAG%"
    call :Log "Downloading llama.cpp pre-built release (tag: %tag%)…"

    set "archive_url=https://github.com/ggml-org/llama.cpp/releases/download/%tag%/llama-%tag%-bin-x86_64-w64-mingw32.tar.gz"
    set "tmp_dir=%TEMP%\llama_install_%%RANDOM%"
    mkdir "%tmp_dir%"

    call :Log "Downloading archive…"
    curl -fSL -o "%tmp_dir%\llama.tar.gz" "%archive_url%" || goto :install_fail

    mkdir "%LLAMACPP_DIR%"
    tar -xzf "%tmp_dir%\llama.tar.gz" -C "%tmp_dir%"

    REM Find llama-server.exe
    for /f "delims=" %%f in ('dir /b /s "%tmp_dir%\llama-server.exe" 2^>nul') do (
        set "server_path=%%f"
    )

    if not defined server_path (
        echo [error] Could not locate llama-server.exe in the downloaded archive. >&2
        rmdir /s /q "%tmp_dir%"
        exit /b 1
    )

    REM Copy the payload directory (may be in bin\ or directly in archive root)
    for /d %%d in ("%tmp_dir%\*") do (
        xcopy /e /i /y "%%d" "%LLAMACPP_DIR%\" 2>nul || (
            REM Try deeper nesting
            for /d %%dd in ("%%d\*") do (
                xcopy /e /i /y "%%dd" "%LLAMACPP_DIR%\" 2>nul
            )
        )
    )

    rmdir /s /q "%tmp_dir%"

    if not exist "%LLAMACPP_DIR%\llama-server.exe" (
        echo [error] llama-server.exe not found after extraction. >&2
        exit /b 1
    )

    call :Log "llama-server installed (tag: %tag%)."
    goto :eof

:install_fail
    echo [error] Installation failed. Check your internet connection and try again. >&2
    exit /b 1

REM ---------------------------------------------------------------------------
REM Download a single model + mmproj
REM ---------------------------------------------------------------------------
:DownloadModel
    set "key=%~1"
    set "model_dir=%MODEL_BASE_DIR%\~"
    call set "model_dir=%%MODEL_BASE_DIR%%\!modelName!"
    set "model_file=%~2"
    set "mmproj_file=%~3"
    set "model_url=%~4"
    set "mmproj_url=%~5"

    if not exist "%model_dir%" mkdir "%model_dir%"

    if not exist "%model_dir%\%model_file%" (
        call :Log "Downloading model…"
        curl -fSL -C - -o "%model_dir%\%model_file%" "%model_url%" || (
            echo [warn] Model download failed: %model_file%
            exit /b 1
        )
    ) else (
        call :Log "Model already present: %model_file%"
    )

    if not exist "%model_dir%\%mmproj_file%" (
        call :Log "Downloading mmproj…"
        curl -fSL -C - -o "%model_dir%\%mmproj_file%" "%mmproj_url%" || (
            echo [warn] mmproj download failed: %mmproj_file%
            exit /b 1
        )
    ) else (
        call :Log "mmproj already present: %mmproj_file%"
    )

    goto :eof

REM ---------------------------------------------------------------------------
REM Start llama-server
REM ---------------------------------------------------------------------------
:StartServer
    set "key=%~1"
    set "model_dir=%MODEL_BASE_DIR%\~"
    call set "model_dir=%%MODEL_BASE_DIR%%\!modelName!"
    set "model_file=%~2"
    set "mmproj_file=%~3"

    if not exist "%model_dir%\%model_file%" (
        echo [error] Model file missing: %model_dir%\%model_file% >&2
        exit /b 1
    )

    set "PATH=%LLAMACPP_DIR%;%PATH%"

    call :Log "Starting llama-server (%modelName%)…"
    call :Log "  Model: %model_dir%\%model_file%"
    call :Log "  Port:  %UNIFIED_PORT%"

    set "mmproj_args="
    if exist "%model_dir%\%mmproj_file%" (
        set "mmproj_args=--mmproj %model_dir%\%mmproj_file%"
    ) else (
        call :Log "  mmproj not found — running text-only."
    )

    set "gpu_layers=0"
    where nvidia-smi >nul 2>&1 && set "gpu_layers=999"

    if "%key%"=="gemma4" (
        if exist "%model_dir%\mtp-gemma-4-26B-A4B-it.gguf" (
            call :Log "  MTP: on"
            llama-server -m "%model_dir%\%model_file%" %mmproj_args% ^
                --spec-type draft-mtp --spec-draft-model "%model_dir%\mtp-gemma-4-26B-A4B-it.gguf" ^
                --alias "%key%" --jinja --flash-attn on ^
                -c !modelContext! -n !modelNpredict! ^
                --cache-type-k !modelCacheTypeK! --cache-type-v !modelCacheTypeV! ^
                --batch-size !modelBatchSize! --ubatch-size !modelUBatchSize! ^
                --temp !modelTemp! --top-p !modelTopP! --top-k !modelTopK! ^
                --host 0.0.0.0 --port %UNIFIED_PORT% --n-gpu-layers %gpu_layers%
        ) else (
            call :Log "  MTP: off"
            llama-server -m "%model_dir%\%model_file%" %mmproj_args% ^
                --alias "%key%" --jinja --flash-attn on ^
                -c !modelContext! -n !modelNpredict! ^
                --cache-type-k !modelCacheTypeK! --cache-type-v !modelCacheTypeV! ^
                --batch-size !modelBatchSize! --ubatch-size !modelUBatchSize! ^
                --temp !modelTemp! --top-p !modelTopP! --top-k !modelTopK! ^
                --host 0.0.0.0 --port %UNIFIED_PORT% --n-gpu-layers %gpu_layers%
        )
    ) else if "%key%"=="gemma4_small" (
        llama-server -m "%model_dir%\%model_file%" %mmproj_args% ^
            --alias "%key%" --jinja --flash-attn on ^
            -c !modelContext! -n !modelNpredict! ^
            --cache-type-k !modelCacheTypeK! --cache-type-v !modelCacheTypeV! ^
            --batch-size !modelBatchSize! --ubatch-size !modelUBatchSize! ^
            --temp !modelTemp! --top-p !modelTopP! --top-k !modelTopK! ^
            --host 0.0.0.0 --port %UNIFIED_PORT% --n-gpu-layers %gpu_layers%
    ) else (
        echo [error] Unknown model key: %key% >&2
        exit /b 1
    )

    goto :eof

REM ---------------------------------------------------------------------------
REM Main
REM ---------------------------------------------------------------------------
set "selected=%~1"

if "%selected%"=="" (
    echo.
    echo ============================================
    echo   Walbert — llama.cpp Server (Windows)
    echo ============================================
    echo.
    echo   1) Gemma-4-26B-A4B-it    (port 8080, 256K ctx, MTP)
    echo   2) Gemma-4-E4B-it       (port 8080, 128K ctx)
    echo   3) Download ALL models
    echo   0) Exit
    echo.
    set /p "choice=Select model [1-3, 0=exit]: "
    if "%choice%"=="1" set "selected=gemma4"
    if "%choice%"=="2" set "selected=gemma4_small"
    if "%choice%"=="3" set "selected=all"
    if "%choice%"=="0" (
        call :Log "Goodbye."
        exit /b 0
    )
)

call :InstallLlamacpp

if "%selected%"=="all" (
    for %%k in (%MODEL_KEYS%) do (
        set "modelName="
        call set "modelName=%%modelName:%%"
        call :ModelName %%k >nul
        call :ModelName %%k
        set "modelFile="
        call set "modelFile=%%modelFile:%%"
        call :ModelFile %%k >nul
        call :ModelFile %%k
        set "mmprojFile="
        call set "mmprojFile=%%mmprojFile:%%"
        call :ModelMmprojFile %%k >nul
        call :ModelMmprojFile %%k
        set "modelUrl="
        call set "modelUrl=%%modelUrl:%%"
        call :ModelUrl %%k >nul
        call :ModelUrl %%k
        set "mmprojUrl="
        call set "mmprojUrl=%%mmprojUrl:%%"
        call :ModelMmprojUrl %%k >nul
        call :ModelMmprojUrl %%k
        call :DownloadModel %%k !modelFile! !mmprojFile! !modelUrl! !mmprojUrl!
    )
    call :Log "All models downloaded. Use %~0 ^<model^> to start a server."
    exit /b 0
)

REM Resolve key
set "resolved="
for %%k in (%MODEL_KEYS%) do (
    if "%%k"=="%selected%" set "resolved=%%k"
)

if "%resolved%"=="" (
    echo [warn] Unknown model: %selected%
    echo Valid choices: %MODEL_KEYS% all
    exit /b 1
)

set "selected=%resolved%"

REM Download model
set "modelName="
call :ModelName %selected% >nul
call :ModelName %selected%
set "modelFile="
call :ModelFile %selected% >nul
call :ModelFile %selected%
set "mmprojFile="
call :ModelMmprojFile %selected% >nul
call :ModelMmprojFile %selected%
set "modelUrl="
call :ModelUrl %selected% >nul
call :ModelUrl %selected%
set "mmprojUrl="
call :ModelMmprojUrl %selected% >nul
call :ModelMmprojUrl %selected%
call :DownloadModel %selected% !modelFile! !mmprojFile! !modelUrl! !mmprojUrl!

REM Start server
set "modelName="
call :ModelName %selected% >nul
call :ModelName %selected%
set "modelFile="
call :ModelFile %selected% >nul
call :ModelFile %selected%
set "mmprojFile="
call :ModelMmprojFile %selected% >nul
call :ModelMmprojFile %selected%
set "modelContext="
call :ModelContext %selected% >nul
call :ModelContext %selected%
set "modelNpredict="
call :ModelNpredict %selected% >nul
call :ModelNpredict %selected%
set "modelCacheTypeK="
call :ModelCacheTypeK %selected% >nul
call :ModelCacheTypeK %selected%
set "modelCacheTypeV="
call :ModelCacheTypeV %selected% >nul
call :ModelCacheTypeV %selected%
set "modelBatchSize="
call :ModelBatchSize %selected% >nul
call :ModelBatchSize %selected%
set "modelUBatchSize="
call :ModelUBatchSize %selected% >nul
call :ModelUBatchSize %selected%
set "modelTemp="
call :ModelTemp %selected% >nul
call :ModelTemp %selected%
set "modelTopP="
call :ModelTopP %selected% >nul
call :ModelTopP %selected%
set "modelTopK="
call :ModelTopK %selected% >nul
call :ModelTopK %selected%

call :StartServer %selected% !modelFile! !mmprojFile!
