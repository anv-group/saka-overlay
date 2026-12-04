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

set "SEVENZIP="
where 7z >nul 2>&1 && set "SEVENZIP=7z"
if not defined SEVENZIP if exist "C:\Program Files\7-Zip\7z.exe" set "SEVENZIP=C:\Program Files\7-Zip\7z.exe"

if defined SEVENZIP (
    echo [*] Mengemas dist\SAKA-Overlay-win64.7z (LZMA2^)...
    if exist "dist\SAKA-Overlay-win64.7z" del /F /Q "dist\SAKA-Overlay-win64.7z"
    pushd dist
    "%SEVENZIP%" a -t7z -mx=9 -ms=on "SAKA-Overlay-win64.7z" "SAKA-Overlay"
    if errorlevel 1 (
        popd
        echo [X] Gagal membuat arsip 7z!
        pause
        exit /b 1
    )
    popd
    echo.
    echo [OK] Build selesai:
    for %%I in ("dist\SAKA-Overlay-win64.7z") do echo     7Z : %%~fI (%%~zI bytes^)
) else (
    echo [*] 7-Zip tidak ditemukan, mengemas dist\SAKA-Overlay-win64.zip...
    if exist "dist\SAKA-Overlay-win64.zip" del /F /Q "dist\SAKA-Overlay-win64.zip"
    tar -a -c -f "dist\SAKA-Overlay-win64.zip" -C "dist" "SAKA-Overlay"
    if %ERRORLEVEL% NEQ 0 (
        echo [X] Gagal membuat arsip ZIP!
        pause
        exit /b 1
    )
    echo.
    echo [OK] Build selesai:
    for %%I in ("dist\SAKA-Overlay-win64.zip") do echo     ZIP: %%~fI (%%~zI bytes^)
)
echo     EXE: %~dp0dist\SAKA-Overlay\SAKA-Overlay.exe
echo.
