@echo off
title SAKA Overlay - Build Release Package
cd /d "%~dp0"

echo ===================================================
echo     SAKA Overlay - Build Release (.exe + .zip)
echo ===================================================
echo.

echo [*] Menyiapkan virtual environment bersih (.venv)...
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if %ERRORLEVEL% NEQ 0 (
        echo [X] Gagal membuat .venv!
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
    if %ERRORLEVEL% NEQ 0 (
        echo [X] Gagal menginstal dependensi ke .venv!
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -m PyInstaller --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    ".venv\Scripts\python.exe" -m pip install pyinstaller
)

echo [*] Membangun SAKA-Overlay (--onedir)...
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm saka_overlay.spec
if %ERRORLEVEL% NEQ 0 (
    echo [X] Build PyInstaller gagal!
    pause
    exit /b 1
)

echo [*] Menyalin file data user (writable) ke sebelah SAKA-Overlay.exe...
if exist "whitelist.csv" copy /Y "whitelist.csv" "dist\SAKA-Overlay\whitelist.csv" >nul
if exist "blacklist.csv" copy /Y "blacklist.csv" "dist\SAKA-Overlay\blacklist.csv" >nul
if exist "kamus_custom.csv" (
    copy /Y "kamus_custom.csv" "dist\SAKA-Overlay\kamus_custom.csv" >nul
) else (
    echo word,datetime> "dist\SAKA-Overlay\kamus_custom.csv"
)

echo [*] Mengemas dist\SAKA-Overlay-win64.zip...
if exist "dist\SAKA-Overlay-win64.zip" del /F /Q "dist\SAKA-Overlay-win64.zip"
tar -a -c -f "dist\SAKA-Overlay-win64.zip" -C "dist" "SAKA-Overlay"
if %ERRORLEVEL% NEQ 0 (
    echo [X] Gagal membuat arsip ZIP!
    pause
    exit /b 1
)

echo.
echo [OK] Build selesai:
for %%I in ("dist\SAKA-Overlay-win64.zip") do echo     ZIP: %%~fI (%%~zI bytes)
echo     EXE: %~dp0dist\SAKA-Overlay\SAKA-Overlay.exe
echo.
