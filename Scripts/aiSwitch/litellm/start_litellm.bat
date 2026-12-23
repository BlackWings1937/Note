@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "KEY_FILE=%~dp0gemini_key.txt"
if not exist "%KEY_FILE%" (
    echo 未找到 gemini_key.txt，请在本目录新建该文件并粘贴你的 Gemini API Key。
    pause
    exit /b 1
)
set /p GEMINI_API_KEY=<"%KEY_FILE%"
if "%GEMINI_API_KEY%"=="" (
    echo gemini_key.txt 为空，请先粘贴你的 Gemini API Key。
    pause
    exit /b 1
)

rem 与切换器里 Gemini 配置的 TOKEN 及 litellm_config.yaml 的 master_key 保持一致
set "LITELLM_MASTER_KEY=sk-local-123456"
rem 防止 Clash 等系统代理把本地 127.0.0.1:4000 转发出去
set "NO_PROXY=127.0.0.1,localhost"

set "LITELLM_EXE=%USERPROFILE%\.local\bin\litellm.exe"
if not exist "%LITELLM_EXE%" set "LITELLM_EXE=litellm"

echo 正在启动 LiteLLM 代理 (http://127.0.0.1:4000) ...
"%LITELLM_EXE%" --config "%~dp0litellm_config.yaml" --port 4000 --host 127.0.0.1
pause
