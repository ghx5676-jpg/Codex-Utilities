@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv-py313\Scripts\python.exe"
set "QT_QPA_PLATFORM=offscreen"
"%PY%" -c "import engine; x='local-test'; assert engine.reveal(engine.protect(x))==x; print('Windows DPAPI OK')"
if errorlevel 1 goto fail
"%PY%" -m unittest discover -s tests
if errorlevel 1 goto fail
"%PY%" sdk_check.py
if errorlevel 1 goto fail
echo [OK] Offline checks passed.
pause
exit /b 0
:fail
echo [ERROR] Check failed. Run install.bat before checking.
pause
exit /b 1
