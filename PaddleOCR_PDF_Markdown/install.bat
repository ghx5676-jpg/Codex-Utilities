@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto path_error
title PaddleOCR PDF to Markdown - Installer

set "VENV_DIR=%~dp0.venv-py313"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

echo ==============================================
echo   PaddleOCR PDF to Markdown - Installer
echo ==============================================
echo.

if exist "%VENV_PY%" goto check_existing_venv

echo [1/4] Looking for 64-bit Python 3.13...
where py >nul 2>nul
if not errorlevel 1 goto try_python_launcher
where python >nul 2>nul
if not errorlevel 1 goto try_path_python
goto python_missing

:try_python_launcher
py -3.13 --version >nul 2>nul
if errorlevel 1 goto try_path_python
echo Creating virtual environment with Python 3.13...
py -3.13 -m venv "%VENV_DIR%"
if errorlevel 1 goto install_failed
goto install_packages

:try_path_python
python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if errorlevel 1 goto python_missing
echo Creating virtual environment with Python 3.13 from PATH...
python -m venv "%VENV_DIR%"
if errorlevel 1 goto install_failed
goto install_packages

:check_existing_venv
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32 else 1)" >nul 2>nul
if errorlevel 1 goto wrong_venv

echo [INFO] Found existing Python 3.13 virtual environment.

:install_packages
echo.
echo [2/4] Upgrading pip...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 goto install_failed

echo.
echo [3/4] Installing the prebuilt PyYAML wheel...
"%VENV_PY%" -m pip install --only-binary=:all: "PyYAML==6.0.2"
if errorlevel 1 goto install_failed

echo.
echo [4/4] Installing PaddleOCR SDK and application dependencies...
"%VENV_PY%" -m pip install --prefer-binary -r "%~dp0requirements.txt"
if errorlevel 1 goto install_failed

echo.
echo [CHECK] Verifying PaddleOCR SDK import...
"%VENV_PY%" -c "import win32crypt, PySide6.QtWidgets; from paddleocr import PaddleOCRClient; print('PaddleOCR SDK import OK')"
if errorlevel 1 goto install_failed

echo.
echo [OK] Installation completed. You can now run start.bat.
echo.
pause
exit /b 0

:python_missing
echo.
echo [ERROR] 64-bit Python 3.13 was not found.
echo This project currently targets Python 3.13 because Python 3.14
echo is not the selected installation target for this release.
echo Install Python 3.13 (64-bit), enable the Python Launcher, then run install.bat again.
echo Download: https://www.python.org/downloads/release/python-31317/
echo.
pause
exit /b 1

:wrong_venv
echo.
echo [ERROR] The existing .venv-py313 folder is not a Python 3.13 environment.
echo Rename or remove that folder, then run install.bat again.
echo Your existing .venv folder is not modified by this installer.
echo.
pause
exit /b 1

:install_failed
echo.
echo [ERROR] Installation or SDK verification failed.
echo Keep this window open and send the complete error text for diagnosis.
echo.
pause
exit /b 1

:path_error
echo [ERROR] Could not switch to the application folder.
pause
exit /b 1
