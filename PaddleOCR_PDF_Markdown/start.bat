@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto path_error
title PaddleOCR PDF to Markdown

set "VENV_PY=%~dp0.venv-py313\Scripts\python.exe"
echo ==============================================
echo   PaddleOCR PDF to Markdown
echo ==============================================
echo.

if not exist "%VENV_PY%" goto sdk_missing

echo [CHECK] Verifying PaddleOCR SDK...
"%VENV_PY%" -c "import win32crypt, PySide6.QtWidgets; from paddleocr import PaddleOCRClient" >nul 2>nul
if errorlevel 1 goto sdk_missing

echo [INFO] Starting with the project's Python 3.13 environment.
"%VENV_PY%" "%~dp0main.py"
set "APP_EXIT=%ERRORLEVEL%"
if "%APP_EXIT%"=="0" goto normal_exit

echo.
echo [ERROR] The application exited with code %APP_EXIT%.
echo Keep this window open and send the error text for diagnosis.
echo.
pause
exit /b %APP_EXIT%

:sdk_missing
echo [ERROR] The project's Python 3.13 environment or PaddleOCR SDK is missing.
echo Please install 64-bit Python 3.13, then run install.bat first.
echo Do not launch main.py directly for normal use; it may use another Python version.
echo.
pause
exit /b 1

:normal_exit
exit /b 0

:path_error
echo [ERROR] Could not switch to the application folder.
pause
exit /b 1
