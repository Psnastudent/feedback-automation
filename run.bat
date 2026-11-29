@echo off
setlocal
cd /d "%~dp0"

set "PY_EXE="
set "PY_ARGS="

where python >nul 2>&1
if %errorlevel%==0 (
    python -c "import sys" >nul 2>&1
    if %errorlevel%==0 set "PY_EXE=python"
)

if not defined PY_EXE (
    where py >nul 2>&1
    if %errorlevel%==0 (
        py -3 -c "import sys" >nul 2>&1
        if %errorlevel%==0 (
            set "PY_EXE=py"
            set "PY_ARGS=-3"
        )
    )
)

if not defined PY_EXE (
    for %%P in (
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
        "C:\Python312\python.exe"
        "C:\Python311\python.exe"
    ) do (
        if exist %%P (
            set "PY_EXE=%%~P"
            goto :found_py
        )
    )
)

:found_py
if not defined PY_EXE (
    echo [ERROR] Python 3 was not found on this PC.
    echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

echo Using Python: "%PY_EXE%" %PY_ARGS%
"%PY_EXE%" %PY_ARGS% -c "import playwright" >nul 2>&1
if %errorlevel% neq 0 (
    echo Installing Playwright and Chromium browser - first-time setup...
    "%PY_EXE%" %PY_ARGS% -m pip install playwright
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install playwright.
        pause
        exit /b 1
    )
    "%PY_EXE%" %PY_ARGS% -m playwright install chromium
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install Chromium browser.
        pause
        exit /b 1
    )
)

"%PY_EXE%" %PY_ARGS% fill_feedback.py %*
pause
