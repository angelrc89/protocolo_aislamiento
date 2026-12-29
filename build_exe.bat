@echo off
setlocal
REM ============================================================
REM  Builds ProtocoloAislamiento.exe (Windows) with PyInstaller
REM  Requires Python 3.9+ installed (python.org, with "Add to PATH")
REM  Run from the folder that contains llenar_protocolo.py and plantilla.pdf
REM ============================================================
cd /d "%~dp0"

REM --- Buscar Python ---
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python not found. Install it from https://www.python.org
    pause
    exit /b 1
)

if not exist "llenar_protocolo.py" (
    echo [ERROR] llenar_protocolo.py is not in this folder.
    pause
    exit /b 1
)
if not exist "plantilla.pdf" (
    echo [ERROR] plantilla.pdf is not in this folder.
    pause
    exit /b 1
)

REM --- Clean virtual environment (smaller .exe, no conflicts) ---
if not exist ".venv_build\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv_build || goto :error
)
set "VPY=.venv_build\Scripts\python.exe"

echo Installing dependencies...
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install -r requirements.txt pyinstaller || goto :error

REM --- Clean previous builds ---
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist ProtocoloAislamiento.spec del /q ProtocoloAislamiento.spec

echo Building...
"%VPY%" -m PyInstaller ^
    --noconfirm ^
    --onefile ^
    --windowed ^
    --name ProtocoloAislamiento ^
    --add-data "plantilla.pdf;." ^
    --collect-all anthropic ^
    --hidden-import win32clipboard ^
    --hidden-import win32com.client ^
    --hidden-import PIL._tkinter_finder ^
    --hidden-import numpy ^
    llenar_protocolo.py || goto :error

REM Copy the template next to the .exe (it can be replaced without rebuilding)
copy /y "plantilla.pdf" "dist\plantilla.pdf" >nul

echo.
echo ============================================================
echo  Done: dist\ProtocoloAislamiento.exe
echo  Reading: free with claude.ai or offline assisted entry.
echo ============================================================
pause
exit /b 0

:error
echo.
echo [ERROR] The build failed. Check the messages above.
pause
exit /b 1
