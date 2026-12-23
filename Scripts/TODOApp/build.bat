@echo off
setlocal

cd /d "%~dp0"

echo ============================================
echo  Packaging main.py into exe (PyInstaller)
echo ============================================

REM Ensure PyInstaller is available
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [1/3] PyInstaller not found, installing...
    python -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo Failed to install PyInstaller. Check your Python/pip setup.
        pause
        exit /b 1
    )
) else (
    echo [1/3] PyInstaller is ready.
)

REM Install project dependencies
echo [2/3] Installing project dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo Failed to install dependencies.
    pause
    exit /b 1
)

REM Clean previous build artifacts
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist TODOApp.spec del /q TODOApp.spec

REM Package: single file, no console window
echo [3/3] Packaging...
python -m PyInstaller --onefile --windowed --clean --name TODOApp main.py

if errorlevel 1 (
    echo.
    echo Packaging failed. See errors above.
    pause
    exit /b 1
)

echo.
echo ============================================
echo  Done! Output: %~dp0dist\TODOApp.exe
echo ============================================
pause
