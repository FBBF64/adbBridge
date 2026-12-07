@echo off
REM Build adbBridge.exe with PyInstaller.
REM
REM Produces a single file: dist\adbBridge.exe
REM Copy it anywhere and double-click it - no Python needed on the target PC.
REM
REM Requires: PyInstaller (pip install pyinstaller)

setlocal
cd /d "%~dp0"

echo ============================================================
echo  Building adbBridge.exe
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: "python" was not found on PATH.
    goto :failed
)

python -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo ERROR: PyInstaller is not installed.  Run:
    echo     pip install pyinstaller
    goto :failed
)

REM The app minimises to the tray, so a "closed" window can still be running and
REM holding dist\adbBridge.exe open. Catch that here instead of letting the
REM build die with a confusing PermissionError.
tasklist /FI "IMAGENAME eq adbBridge.exe" 2>nul | find /I "adbBridge.exe" >nul
if not errorlevel 1 (
    echo ERROR: adbBridge.exe is still running.
    echo        Right-click its tray icon, choose Exit, then run this again.
    goto :failed
)

echo Cleaning previous build...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo Building ^(this takes a minute or two^)...
python -m PyInstaller ^
    --noconfirm --clean --onefile --windowed ^
    --name adbBridge ^
    --icon app.ico ^
    --add-data "app.ico;." ^
    adbbridge.py
if errorlevel 1 goto :failed

if not exist "dist\adbBridge.exe" (
    echo ERROR: the build finished but adbBridge.exe is missing.
    goto :failed
)

echo.
echo ============================================================
echo  Done:  dist\adbBridge.exe
echo ============================================================
echo.
echo  Double-click it, or put a shortcut on your desktop.
echo.
pause
exit /b 0

:failed
echo.
echo BUILD FAILED - see the messages above.
echo.
pause
exit /b 1
