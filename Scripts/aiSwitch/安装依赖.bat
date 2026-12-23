@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================
echo   Claude 环境变量切换器 - 依赖安装脚本
echo ==============================================
echo.

echo [1/4] 检查 uv 工具...
set "UV_EXE="
for /f "delims=" %%i in ('where uv 2^>nul') do (
    set "UV_EXE=%%i"
    goto :uv_found
)
if exist "%USERPROFILE%\.local\bin\uv.exe" (
    set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
    goto :uv_found
)

where winget >nul 2>nul
if not errorlevel 1 (
    echo 未检测到 uv，尝试通过 winget 安装 astral-sh.uv ...
    winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
        goto :uv_found
    )
    for /f "delims=" %%i in ('where uv 2^>nul') do (
        set "UV_EXE=%%i"
        goto :uv_found
    )
)

echo [提示] 未检测到 uv，将尝试回退使用系统 Python pip。
goto :install_litellm_pip

:uv_found
echo 已找到 uv: %UV_EXE%
echo.

echo [2/4] 检查并安装 litellm[proxy]...
if exist "%USERPROFILE%\.local\bin\litellm.exe" (
    echo 已检测到 litellm.exe: %USERPROFILE%\.local\bin\litellm.exe
    set /p DO_UPGRADE="是否升级到最新版本？(y/N): "
    if /i "!DO_UPGRADE!"=="y" (
        "%UV_EXE%" tool install --upgrade "litellm[proxy]"
    ) else (
        echo 跳过升级。
    )
) else (
    "%UV_EXE%" tool install "litellm[proxy]"
    if errorlevel 1 (
        echo [错误] uv 安装 litellm 失败，请检查网络或代理设置后重试。
        pause
        exit /b 1
    )
)
goto :check_python

:install_litellm_pip
echo [2/4] 尝试使用 pip 安装 litellm[proxy]...
where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 uv 也未检测到 Python，无法安装 litellm。
    echo 请先安装 uv ^(winget install --id astral-sh.uv^) 或 Python 3.10+ 后重试。
    pause
    exit /b 1
)
python -m pip install --upgrade "litellm[proxy]"
if errorlevel 1 (
    echo [错误] pip 安装 litellm 失败，请检查网络后重试。
    pause
    exit /b 1
)

:check_python
echo.
echo [3/4] 检查运行方式依赖...
where pythonw >nul 2>nul
if errorlevel 1 (
    echo [提示] 未检测到 pythonw：可直接运行 dist\ClaudeEnvSwitcher.exe（无需装 Python）
) else (
    for /f "delims=" %%p in ('python --version 2^>^&1') do echo 已检测到 %%p（支持 启动切换器.bat 与 dist\ClaudeEnvSwitcher.exe）
)
echo.

echo [4/4] 检查 Gemini API Key (litellm\gemini_key.txt)...
if not exist "%~dp0litellm" mkdir "%~dp0litellm"
set "KEY_FILE=%~dp0litellm\gemini_key.txt"
set "HAS_KEY="
if exist "%KEY_FILE%" (
    for /f "usebackq tokens=* delims=" %%k in ("%KEY_FILE%") do (
        set "LINE=%%k"
        if not "!LINE!"=="" if not "!LINE:~0,1!"=="#" set "HAS_KEY=1"
    )
)
if defined HAS_KEY (
    echo 已配置 gemini_key.txt。
) else (
    set /p INPUT_KEY="请输入 AI Studio 的 Gemini API Key（回车跳过）: "
    if not "!INPUT_KEY!"=="" (
        >"%KEY_FILE%" echo !INPUT_KEY!
        echo 已保存到 %KEY_FILE%
    ) else (
        echo 已跳过；首次切换到 Gemini 时切换器会弹窗提示输入。
    )
)

echo.
echo 完成！可直接运行 dist\ClaudeEnvSwitcher.exe，切换到 Gemini 时会自动拉起 LiteLLM 代理。
pause
