#!/usr/bin/env bash
set -e

echo "======================================================="
echo "   Starting Smart Placement Tracker Application"
echo "   Tech Stack: Python FastAPI + Local MySQL (8.0.13+)"
echo "======================================================="

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

# 1. Check / self-heal .env (auto-migrate legacy Supabase/PostgreSQL .env)
if [ -f .env ] && grep -qiE "SUPABASE_|postgres://|postgresql://" .env 2>/dev/null; then
    BAK=".env.supabase.bak"
    if [ -f "$BAK" ]; then
        BAK=".env.supabase.$(date +%Y%m%d_%H%M%S).bak"
    fi
    echo "[WARNING] Detected outdated Supabase/PostgreSQL .env!"
    cp .env "$BAK"
    if [ -f .env.example ]; then
        cp .env.example .env
        echo "[INFO] Backed up old .env to ${BAK} and created fresh Local MySQL .env."
    fi
    echo ""
fi

if [ ! -f .env ]; then
    echo "[WARNING] .env file not found in root folder!"
    if [ -f .env.example ]; then
        echo "[INFO] Copying .env.example to .env as starting template..."
        cp .env.example .env
        echo "[IMPORTANT] Please edit .env and set your local MySQL credentials."
    fi
    echo ""
fi

# Extract PORT from .env (default: 8080)
APP_PORT=$(grep -E '^PORT=' .env 2>/dev/null | tail -n 1 | cut -d '=' -f2- | tr -d ' "\r' | tr -d "'")
if [ -z "$APP_PORT" ]; then
    APP_PORT="8080"
fi

# Ensure local upload directory exists
mkdir -p uploads/resumes

# 2. Check Python 3
PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

if [ -z "$PYTHON_BIN" ]; then
    echo "[ERROR] Python 3 is not installed or not in PATH."
    echo "Please install Python 3.9+:"
    echo "  macOS:  brew install python3"
    echo "  Ubuntu: sudo apt update && sudo apt install -y python3 python3-pip python3-venv"
    exit 1
fi

# 3. Setup or self-heal Virtual Environment (.venv)
if [ -x ".venv/bin/python" ]; then
    if ! .venv/bin/python -c "import sys" >/dev/null 2>&1; then
        echo "[WARNING] Detected corrupted or moved .venv. Rebuilding..."
        rm -rf .venv
    else
        echo "[INFO] Verified existing Python virtual environment (.venv)."
    fi
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "[INFO] Creating Python virtual environment (.venv)..."
    $PYTHON_BIN -m venv .venv
fi

# Activate virtual environment
source .venv/bin/activate

# 4. Install Dependencies
echo "[INFO] Checking and installing Python dependencies..."
python -m pip install -r backend/requirements.txt --disable-pip-version-check || {
    echo "[WARNING] First pip install attempt failed. Retrying..."
    python -m pip install -r backend/requirements.txt
}

# 5. Self-heal .env (strong JWT_SECRET & legacy Supabase migration) + Local MySQL Check
echo ""
set +e
python backend/preflight_mysql.py --init-env
ENV_RC=$?
set -e
if [ "$ENV_RC" -eq 2 ]; then
    echo "[WARNING] .env still contains the '<your-mysql-password>' placeholder!"
    echo "          Update DB_PASS in .env with your local MySQL password."
    if [ -t 0 ]; then
        read -r -p "Press Enter to continue checking MySQL (or Ctrl+C to edit .env first)... " _
    fi
fi

echo "[INFO] Checking local MySQL database..."

DB_INFO=$(python backend/preflight_mysql.py --print-target 2>/dev/null || echo "localhost|3306")
IFS='|' read -r DB_HOST DB_PORT <<< "$DB_INFO"
DB_HOST="${DB_HOST:-localhost}"
DB_PORT="${DB_PORT:-3306}"

check_mysql_port() {
    python backend/preflight_mysql.py --check-port >/dev/null 2>&1
}

is_local_host=0
case "$DB_HOST" in
    localhost|127.0.0.1|::1) is_local_host=1 ;;
esac

if ! check_mysql_port; then
    echo "[WARNING] MySQL is not reachable on ${DB_HOST}:${DB_PORT}."
    if [ "$is_local_host" -eq 1 ]; then
        echo "[INFO] Attempting to start local MySQL service automatically..."
        started=0

        if command -v systemctl >/dev/null 2>&1; then
            for svc in mysql mysqld mariadb; do
                if systemctl list-unit-files "${svc}.service" >/dev/null 2>&1; then
                    if systemctl start "$svc" >/dev/null 2>&1; then
                        echo "[INFO] Started systemd service: ${svc}"
                        started=1
                        break
                    elif command -v sudo >/dev/null 2>&1; then
                        echo "[INFO] Requesting sudo to start ${svc}..."
                        if sudo systemctl start "$svc" >/dev/null 2>&1; then
                            echo "[INFO] Started systemd service: ${svc}"
                            started=1
                            break
                        fi
                    fi
                fi
            done
        elif command -v service >/dev/null 2>&1; then
            for svc in mysql mysqld mariadb; do
                if service "$svc" start >/dev/null 2>&1 || (command -v sudo >/dev/null 2>&1 && sudo service "$svc" start >/dev/null 2>&1); then
                    echo "[INFO] Started service: ${svc}"
                    started=1
                    break
                fi
            done
        elif command -v brew >/dev/null 2>&1; then
            for svc in mysql mysql@8.4 mysql@8.0; do
                if brew services list 2>/dev/null | grep -q "^${svc} "; then
                    if brew services start "$svc" >/dev/null 2>&1; then
                        echo "[INFO] Started Homebrew service: ${svc}"
                        started=1
                        break
                    fi
                fi
            done
        fi

        if [ "$started" -eq 1 ]; then
            for _ in $(seq 1 15); do
                if check_mysql_port; then
                    break
                fi
                sleep 1
            done
        fi

        if ! check_mysql_port; then
            echo "[ERROR] Could not connect to local MySQL on ${DB_HOST}:${DB_PORT}."
            echo "        Required version: MySQL 8.0.13+ (MySQL 8.4 LTS recommended)."
            echo "        Ubuntu/Debian: sudo apt update && sudo apt install -y mysql-server && sudo systemctl enable --now mysql"
            echo "        macOS:         brew install mysql@8.4 && brew services start mysql@8.4"
            echo "        Then configure .env and re-run ./run.sh."
            exit 1
        fi
    else
        echo "[ERROR] Remote MySQL host ${DB_HOST}:${DB_PORT} is unreachable."
        echo "        Check network/firewall and DB_HOST/DB_PORT in .env."
        exit 1
    fi
fi

# Verify credentials, version >= 8.0.13, database existence (auto-create if permitted), and table count
if ! python backend/preflight_mysql.py; then
    echo ""
    echo "[ERROR] Stopping startup because MySQL connection failed."
    echo "        Fix .env / MySQL credentials above and re-run ./run.sh."
    exit 1
fi

# 6. Launch Application
echo ""
echo "======================================================="
echo "Application is ready!"
echo "Web Application: http://localhost:${APP_PORT}/index.html"
echo "Admin Portal:    http://localhost:${APP_PORT}/admin.html"
echo "Exam Portal:     http://localhost:${APP_PORT}/exam.html"
echo "API Docs:        http://localhost:${APP_PORT}/docs"
echo "======================================================="
echo ""

# Try opening default browser in background
if command -v xdg-open >/dev/null 2>&1; then
    (sleep 2 && xdg-open "http://localhost:${APP_PORT}/index.html" >/dev/null 2>&1) &
elif command -v open >/dev/null 2>&1; then
    (sleep 2 && open "http://localhost:${APP_PORT}/index.html" >/dev/null 2>&1) &
fi

python backend/run.py
