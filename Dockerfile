FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy backend, frontend, docs, database schema, and configuration
COPY backend/ ./backend/
COPY public/ ./public/
COPY Documentation.html .
COPY Placement_Tracker_Documentation.pdf .
COPY mysql_setup.sql .
COPY .env.example .env.example

ENV PORT=8080
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS "http://localhost:${PORT}/api/health" || exit 1

CMD ["python", "backend/run.py"]
