@echo off
setlocal enabledelayedexpansion
title Smart Placement Tracker - Startup Runner

echo ======================================================================
echo           SMART PLACEMENT TRACKER - ENTERPRISE LAUNCHER
echo           Tech Stack: Python FastAPI + Local MySQL (8.0.13+)
echo ======================================================================
echo.

cd /d "%~dp0"

:: ----------------------------------------------------------------------
:: 1. CHECK / SELF-HEAL ENVIRONMENT CONFIGURATION (.env)
:: ----------------------------------------------------------------------
if exist .env (
    findstr /i /c:"SUPABASE_" /c:"postgres://" /c:"postgresql://" .env >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        echo [WARNING] Detected outdated Supabase/PostgreSQL .env!
        if exist .env.example (
            copy /y .env .env.supabase.bak >nul
            copy /y .env.example .env >nul
            echo [INFO] Backed up old .env to .env.supabase.bak and replaced with fresh Local MySQL .env.
            echo.
        )
    )
)

if not exist .env (
    echo [NOTICE] .env file not found in root directory!
    if exist .env.example (
        echo [INFO] Creating .env from .env.example template...
        copy .env.example .env >nul
    ) else (
        echo [WARNING] Please ensure a .env file with your database credentials is created.
    )
    echo.
)

REM Check if .env contains unconfigured placeholders
set "NEEDS_SETUP=0"
if exist .env (
    findstr /i /c:"<your-mysql-password>" .env >nul 2>&1
    if !ERRORLEVEL! equ 0 set "NEEDS_SETUP=1"
)

if "!NEEDS_SETUP!"=="1" (
    echo ======================================================================
    echo          FIRST-TIME SETUP: DATABASE CONFIGURATION REQUIRED
    echo ======================================================================
    echo  It looks like this project was freshly cloned or .env is not configured!
    echo  Smart Placement Tracker needs your local MySQL 8.0.13+ credentials.
    echo.
    echo  [1] Open .env in Notepad to enter your credentials (Recommended)
    echo  [2] View the step-by-step Setup Guide (opens Documentation in browser)
    echo  [3] Continue anyway (Skip configuration for now)
    echo ======================================================================
    set "SETUP_CHOICE=1"
    set /p "SETUP_CHOICE=Select an option [1/2/3] (Default: 1): "
    if "!SETUP_CHOICE!"=="1" (
        echo.
        echo [INFO] Opening .env in Notepad...
        echo Please set your local MySQL DB_HOST, DB_NAME, DB_USER, and DB_PASS.
        echo When done, press Ctrl+S to save and close Notepad to continue.
        notepad .env
        echo.
        echo [INFO] Continuing setup...
        echo.
    )
    if "!SETUP_CHOICE!"=="2" (
        echo.
        echo [INFO] Opening documentation guide in your web browser...
        if exist "Documentation.html" start "" "Documentation.html"
        if exist "SETUP_GUIDE.md" start "" "SETUP_GUIDE.md"
        echo Opening .env for editing...
        notepad .env
    )
)

:: Extract configured PORT from .env (Default: 8080)
set "APP_PORT=8080"
if exist .env (
    for /f "tokens=1* delims==" %%A in ('findstr /r /c:"^PORT=" .env 2^>nul') do (
        set "APP_PORT=%%B"
        set "APP_PORT=!APP_PORT:"=!"
        set "APP_PORT=!APP_PORT:'=!"
        set "APP_PORT=!APP_PORT: =!"
    )
)
if "%APP_PORT%"=="" set "APP_PORT=8080"

:: Ensure local upload directory exists
if not exist "uploads\resumes" mkdir "uploads\resumes" >nul 2>&1

:: ----------------------------------------------------------------------
:: 2. DETECT OR REPAIR EXISTING VIRTUAL ENVIRONMENT (.venv)
:: ----------------------------------------------------------------------
if exist ".venv\Scripts\python.exe" (
    REM Verify existing virtualenv is valid and not moved/corrupt
    .venv\Scripts\python.exe -c "import sys" >nul 2>&1
    if errorlevel 1 (
        echo [WARNING] Detected corrupted or moved .venv environment. Rebuilding...
        rmdir /s /q .venv >nul 2>&1
    ) else (
        echo [INFO] Verified existing Python virtual environment ^(.venv^).
        set "PYTHON_CMD=.venv\Scripts\python.exe"
        goto :INSTALL_DEPENDENCIES
    )
)

:: ----------------------------------------------------------------------
:: 3. DETECT SYSTEM PYTHON (3.9+) OR AUTO-INSTALL
:: ----------------------------------------------------------------------
echo [INFO] Detecting Python on host system...
set "SYS_PYTHON="

:: A) Check standard python on PATH
where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        set "SYS_PYTHON=python"
        goto :CREATE_VENV
    )
)

:: B) Check Windows Python launcher (py)
where py >nul 2>&1
if %ERRORLEVEL% equ 0 (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        set "SYS_PYTHON=py -3"
        goto :CREATE_VENV
    )
)

:: C) Check common installation directories
for %%V in (Python313 Python312 Python311 Python310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\%%V\python.exe" (
        set "SYS_PYTHON=%LOCALAPPDATA%\Programs\Python\%%V\python.exe"
        goto :CREATE_VENV
    )
    if exist "%ProgramFiles%\Python\%%V\python.exe" (
        set "SYS_PYTHON=%ProgramFiles%\Python\%%V\python.exe"
        goto :CREATE_VENV
    )
    if exist "%ProgramFiles(x86)%\Python\%%V\python.exe" (
        set "SYS_PYTHON=%ProgramFiles(x86)%\Python\%%V\python.exe"
        goto :CREATE_VENV
    )
)

:: D) If Python is completely missing, download and install silently
echo.
echo ======================================================================
echo [ACTION REQUIRED] Python was not found on your system PATH!
echo To ensure zero-friction setup, this launcher will automatically
echo download and silently install official Python 3.11 now.
echo ======================================================================
echo.

where winget >nul 2>&1
if %ERRORLEVEL% equ 0 (
    echo [INFO] Installing Python 3.11 via Windows Package Manager (winget)...
    winget install Python.Python.3.11 --silent --accept-package-agreements --accept-source-agreements
)

:: Re-check if winget succeeded
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "SYS_PYTHON=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :CREATE_VENV
)

:: Direct fallback download via PowerShell
echo [INFO] Downloading official Python 3.11.9 64-bit installer from python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$url = 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe';" ^
    "$installer = Join-Path $env:TEMP 'python-3.11.9-installer.exe';" ^
    "Write-Host 'Downloading installer... Please wait...';" ^
    "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12;" ^
    "Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing;" ^
    "Write-Host 'Running silent installation...';" ^
    "Start-Process -FilePath $installer -ArgumentList '/quiet InstallAllUsers=0 PrependPath=1 Include_test=0' -Wait;" ^
    "Remove-Item $installer -Force;" ^
    "Write-Host 'Python installation completed!';"

:: Refresh and locate new binary
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PATH=%LOCALAPPDATA%\Programs\Python\Python311;%LOCALAPPDATA%\Programs\Python\Python311\Scripts;%PATH%"
    set "SYS_PYTHON=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :CREATE_VENV
)

where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    set "SYS_PYTHON=python"
    goto :CREATE_VENV
)

echo.
echo [ERROR] Automatic installation could not be completed.
echo Please download Python 3.11+ manually from https://www.python.org/downloads/
echo IMPORTANT: Check the box 'Add python.exe to PATH' during installation!
echo.
pause
exit /b 1

:: ----------------------------------------------------------------------
:: 4. CREATE VIRTUAL ENVIRONMENT (.venv)
:: ----------------------------------------------------------------------
:CREATE_VENV
echo [INFO] Creating Python virtual environment (.venv)...
%SYS_PYTHON% -m venv .venv
if %ERRORLEVEL% neq 0 (
    echo [WARNING] Could not create isolated .venv. Falling back to system Python...
    set "PYTHON_CMD=%SYS_PYTHON%"
    set "PIP_CMD=%SYS_PYTHON% -m pip"
    goto :INSTALL_GLOBAL
)

set "PYTHON_CMD=.venv\Scripts\python.exe"
set "PIP_CMD=.venv\Scripts\pip"

:: ----------------------------------------------------------------------
:: 5. VERIFY AND INSTALL ALL REQUIREMENTS
:: ----------------------------------------------------------------------
:INSTALL_DEPENDENCIES
echo [INFO] Checking and installing all required Python dependencies...
echo [INFO] Target requirements: backend\requirements.txt
echo.

%PYTHON_CMD% -m pip install -r backend\requirements.txt --disable-pip-version-check
if %ERRORLEVEL% neq 0 (
    echo [WARNING] Encountered retryable network notice. Re-running pip install...
    %PYTHON_CMD% -m pip install -r backend\requirements.txt
)
goto :CHECK_MYSQL

:INSTALL_GLOBAL
echo [INFO] Installing dependencies globally...
%PIP_CMD% install -r backend\requirements.txt --disable-pip-version-check

:: ----------------------------------------------------------------------
:: 6. LOCAL MYSQL SELF-HEALING & PRE-FLIGHT CHECK
:: ----------------------------------------------------------------------
:CHECK_MYSQL
echo.
echo [INFO] Checking local MySQL database...

set "DB_HOST=localhost"
set "DB_PORT=3306"
for /f "tokens=1,2 delims=|" %%A in ('%PYTHON_CMD% backend\preflight_mysql.py --print-target 2^>nul') do (
    set "DB_HOST=%%A"
    set "DB_PORT=%%B"
)

%PYTHON_CMD% backend\preflight_mysql.py --check-port >nul 2>&1
if %ERRORLEVEL% equ 0 goto :MYSQL_PREFLIGHT

echo [WARNING] MySQL is not reachable on %DB_HOST%:%DB_PORT%.
set "IS_LOCAL=0"
if /i "%DB_HOST%"=="localhost" set "IS_LOCAL=1"
if "%DB_HOST%"=="127.0.0.1" set "IS_LOCAL=1"
if "%DB_HOST%"=="::1" set "IS_LOCAL=1"

if "%IS_LOCAL%"=="0" (
    echo [ERROR] Remote MySQL host %DB_HOST%:%DB_PORT% is unreachable.
    echo         Check your network connection and DB_HOST/DB_PORT in .env.
    pause
    exit /b 1
)

echo [INFO] Attempting to start local MySQL Windows service...
set "MYSQL_SVC="
for %%S in (MySQL84 MySQL80 MySQL MariaDB) do (
    if "!MYSQL_SVC!"=="" (
        sc query "%%S" >nul 2>&1
        if !ERRORLEVEL! equ 0 set "MYSQL_SVC=%%S"
    )
)

if not "!MYSQL_SVC!"=="" (
    echo [INFO] Found Windows service: !MYSQL_SVC!. Starting...
    net start "!MYSQL_SVC!" >nul 2>&1
    if !ERRORLEVEL! neq 0 (
        echo [WARNING] Could not start !MYSQL_SVC! automatically ^(may need Administrator rights^).
        echo           Right-click run.bat and choose "Run as administrator", or start !MYSQL_SVC! in services.msc.
    ) else (
        echo [INFO] Waiting for MySQL service to accept connections...
        for /l %%I in (1,1,15) do (
            %PYTHON_CMD% backend\preflight_mysql.py --check-port >nul 2>&1
            if !ERRORLEVEL! equ 0 goto :MYSQL_PREFLIGHT
            timeout /t 1 /nobreak >nul
        )
    )
)

%PYTHON_CMD% backend\preflight_mysql.py --check-port >nul 2>&1
if %ERRORLEVEL% equ 0 goto :MYSQL_PREFLIGHT

echo.
echo ======================================================================
echo [ACTION REQUIRED] Local MySQL server is not running or not installed!
echo Required version: MySQL 8.0.13+ ^(MySQL 8.4 LTS recommended^).
echo.
echo  [1] Try installing MySQL 8.4 LTS via winget ^(Oracle.MySQL^)
echo  [2] Open official MySQL download page in browser
echo  [3] Continue anyway ^(if MySQL is starting manually^)
echo  [4] Exit
echo ======================================================================
set "MYSQL_CHOICE=2"
set /p "MYSQL_CHOICE=Select an option [1/2/3/4] (Default: 2): "
if "!MYSQL_CHOICE!"=="1" (
    where winget >nul 2>&1
    if !ERRORLEVEL! equ 0 (
        winget install Oracle.MySQL --accept-package-agreements --accept-source-agreements
        echo [INFO] After MySQL setup finishes, configure .env and re-run run.bat.
    ) else (
        echo [WARNING] winget not available. Opening download page...
        start "" "https://dev.mysql.com/downloads/mysql/"
    )
    pause
    exit /b 1
)
if "!MYSQL_CHOICE!"=="2" (
    start "" "https://dev.mysql.com/downloads/mysql/"
    echo [INFO] Install MySQL 8.4 LTS, update .env, and re-run run.bat.
    pause
    exit /b 1
)
if "!MYSQL_CHOICE!"=="4" exit /b 1

:MYSQL_PREFLIGHT
%PYTHON_CMD% backend\preflight_mysql.py --init-env >nul 2>&1
%PYTHON_CMD% backend\preflight_mysql.py
if !ERRORLEVEL! neq 0 (
    echo.
    echo ======================================================================
    echo [ACTION REQUIRED] MySQL connection check failed!
    echo  [1] Open .env in Notepad to fix DB_USER / DB_PASS / DB_PORT and retry
    echo  [2] Exit and fix MySQL setup manually
    echo ======================================================================
    set "FIX_CHOICE=1"
    set /p "FIX_CHOICE=Select an option [1/2] (Default: 1): "
    if "!FIX_CHOICE!"=="1" (
        notepad .env
        goto :CHECK_MYSQL
    )
    pause
    exit /b 1
)

:: ----------------------------------------------------------------------
:: 7. LAUNCH APPLICATION & OPEN BROWSER
:: ----------------------------------------------------------------------
:LAUNCH_APPLICATION
echo.
echo ======================================================================
echo    APPLICATION IS READY! STARTING SERVERS...
echo ======================================================================
echo    * Student Portal:   http://localhost:%APP_PORT%/index.html
echo    * Exam Portal:      http://localhost:%APP_PORT%/exam.html
echo    * Officer Portal:   http://localhost:%APP_PORT%/admin.html
echo    * Interactive API:  http://localhost:%APP_PORT%/docs
echo    * Documentation:    http://localhost:%APP_PORT%/Documentation.html
echo ======================================================================
echo.

:: Launch default web browser automatically in background after 2 seconds
start "" powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep -Seconds 2; Start-Process 'http://localhost:%APP_PORT%/index.html'"

:: Run Python FastAPI Backend Server
%PYTHON_CMD% backend\run.py

if %ERRORLEVEL% neq 0 (
    echo.
    echo ======================================================================
    echo [ERROR] Application server stopped or encountered an error.
    echo Please verify your local MySQL database connection details in .env.
    echo ======================================================================
    echo.
    pause
)
