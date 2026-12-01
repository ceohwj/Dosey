#!/usr/bin/env bash
# Single-command local launcher:
# - Ensures isolated local Docker Postgres (5433) + Redis (6380) are healthy
# - Applies Alembic migrations and idempotently loads local MFDS eval corpus (if present)
# - Starts FastAPI backend (8001) and Vite frontend (5174) together with Ctrl+C cleanup

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PG_CONTAINER="dosey-rag-eval-pg"
PG_IMAGE="pgvector/pgvector:0.8.6-pg17-bookworm"
LOCAL_PG_PORT="5433"

REDIS_CONTAINER="dosey-local-redis"
REDIS_IMAGE="redis:alpine"
LOCAL_REDIS_PORT="6380"

BACKEND_HOST="127.0.0.1"
BACKEND_PORT="8001"
FRONTEND_HOST="localhost"
FRONTEND_PORT="5174"

DEFAULT_CORPUS_JSONL="${HOME}/.cache/dosey/mfds-corpus/corpus_chunks.jsonl"
LEGACY_CORPUS_JSONL="/tmp/dosey-mfds-eval-corpus/corpus_chunks.jsonl"
DEFAULT_EMBEDDING_CACHE="/tmp/dosey-mfds-eval-corpus/embeddings_cache.json"

MODE="run"
case "${1:-}" in
  "")
    ;;
  --smoke)
    MODE="smoke"
    ;;
  --down)
    MODE="down"
    ;;
  -h|--help)
    cat <<'EOF'
Usage:
  bash scripts/dev_local.sh          Start Postgres(5433), Redis(6380), Backend(8001), Frontend(5174)
  bash scripts/dev_local.sh --smoke  Boot everything, verify HTTP 200 on Backend/Frontend, then exit cleanly
  bash scripts/dev_local.sh --down   Stop local Postgres/Redis Docker containers (data preserved)
EOF
    exit 0
    ;;
  *)
    echo "[ERROR] Unknown option: $1 (try --help)" >&2
    exit 1
    ;;
esac

require_command() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "[ERROR] Required command not found: $cmd" >&2
    exit 1
  fi
}

require_command docker

check_docker_daemon() {
  if command -v python3 >/dev/null 2>&1; then
    if ! python3 -c 'import subprocess, sys; subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)' >/dev/null 2>&1; then
      echo "[ERROR] Docker daemon is not responding (timed out after 5s or stopped). Start/restart Docker Desktop and try again." >&2
      exit 1
    fi
  elif ! docker info >/dev/null 2>&1; then
    echo "[ERROR] Docker daemon is not reachable. Start Docker Desktop and try again." >&2
    exit 1
  fi
}

check_docker_daemon

if [[ "$MODE" == "down" ]]; then
  for name in "$PG_CONTAINER" "$REDIS_CONTAINER"; do
    if docker inspect "$name" >/dev/null 2>&1; then
      if [[ "$(docker inspect -f '{{.State.Running}}' "$name")" == "true" ]]; then
        echo "Stopping $name..."
        docker stop "$name" >/dev/null
      else
        echo "$name is already stopped."
      fi
    else
      echo "$name does not exist."
    fi
  done
  exit 0
fi

require_command uv
require_command node
require_command pnpm
require_command curl

if [[ ! -f "$REPO_ROOT/envs/.local.env" ]]; then
  echo "[ERROR] Missing envs/.local.env. Copy envs/example.local.env to envs/.local.env and set secrets first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source "$REPO_ROOT/envs/.local.env"
set +a

# Local hybrid runtime overrides (macOS host processes + isolated Docker DB/Redis)
export ENV="local"
export DB_HOST="127.0.0.1"
export DB_PORT="$LOCAL_PG_PORT"
export DB_EXPOSE_PORT="$LOCAL_PG_PORT"
export REDIS_HOST="127.0.0.1"
export REDIS_PORT="$LOCAL_REDIS_PORT"
export STORAGE_DIR="$REPO_ROOT/uploads/medical_documents"
mkdir -p "$STORAGE_DIR"

export COOKIE_DOMAIN="localhost"
export CORS_ALLOWED_ORIGINS="http://localhost:${FRONTEND_PORT},http://127.0.0.1:${FRONTEND_PORT},http://localhost:5173"
export SIGNUP_EMAIL_VERIFICATION_REQUIRED="false"

export CHAT_CITATION_RAG_ENABLED="${CHAT_CITATION_RAG_ENABLED:-true}"
export CHAT_CITATION_RAG_WARMUP_NLI="${CHAT_CITATION_RAG_WARMUP_NLI:-true}"
export CHAT_CITATION_RAG_TOP_K="${CHAT_CITATION_RAG_TOP_K:-5}"
export CHAT_CITATION_RAG_MIN_DENSE_SCORE="${CHAT_CITATION_RAG_MIN_DENSE_SCORE:-0.50}"
export CHAT_CLOSED_DEMO_RAG_ENABLED="false"
export PUBLIC_TRACK_F_ENABLED="false"

if [[ -z "${CHAT_CITATION_RAG_EMBEDDING_CACHE_PATH:-}" && -f "$DEFAULT_EMBEDDING_CACHE" ]]; then
  export CHAT_CITATION_RAG_EMBEDDING_CACHE_PATH="$DEFAULT_EMBEDDING_CACHE"
fi

export PYTHONPATH="$REPO_ROOT/apps/backend:$REPO_ROOT/apps:$REPO_ROOT/packages:$REPO_ROOT"

ensure_postgres() {
  if docker inspect "$PG_CONTAINER" >/dev/null 2>&1; then
    if [[ "$(docker inspect -f '{{.State.Running}}' "$PG_CONTAINER")" != "true" ]]; then
      echo "Starting existing Postgres container ($PG_CONTAINER)..."
      docker start "$PG_CONTAINER" >/dev/null
    fi
  else
    echo "Creating Postgres container ($PG_CONTAINER on 127.0.0.1:${LOCAL_PG_PORT})..."
    docker run -d \
      --name "$PG_CONTAINER" \
      -p "127.0.0.1:${LOCAL_PG_PORT}:5432" \
      -e POSTGRES_DB="$DB_NAME" \
      -e POSTGRES_USER="$DB_USER" \
      -e POSTGRES_PASSWORD="$DB_PASSWORD" \
      -e POSTGRES_INITDB_ARGS="--encoding=UTF8" \
      -e TZ="Asia/Seoul" \
      -e PGTZ="Asia/Seoul" \
      "$PG_IMAGE" >/dev/null
  fi

  local attempt=0
  until docker exec "$PG_CONTAINER" pg_isready -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [[ "$attempt" -ge 30 ]]; then
      echo "[ERROR] Postgres container $PG_CONTAINER did not become ready in time." >&2
      exit 1
    fi
    sleep 1
  done
}

ensure_redis() {
  if docker inspect "$REDIS_CONTAINER" >/dev/null 2>&1; then
    local bound_port
    bound_port="$(docker inspect -f '{{(index (index .NetworkSettings.Ports "6379/tcp") 0).HostPort}}' "$REDIS_CONTAINER" 2>/dev/null || docker inspect -f '{{(index (index .HostConfig.PortBindings "6379/tcp") 0).HostPort}}' "$REDIS_CONTAINER" 2>/dev/null || true)"
    if [[ -n "$bound_port" && "$bound_port" != "$LOCAL_REDIS_PORT" ]]; then
      echo "Recreating Redis container ($REDIS_CONTAINER) on port ${LOCAL_REDIS_PORT} (was ${bound_port})..."
      docker rm -f "$REDIS_CONTAINER" >/dev/null
    fi
  fi

  if docker inspect "$REDIS_CONTAINER" >/dev/null 2>&1; then
    if [[ "$(docker inspect -f '{{.State.Running}}' "$REDIS_CONTAINER")" != "true" ]]; then
      echo "Starting existing Redis container ($REDIS_CONTAINER)..."
      docker start "$REDIS_CONTAINER" >/dev/null
    fi
  else
    echo "Creating Redis container ($REDIS_CONTAINER on 127.0.0.1:${LOCAL_REDIS_PORT})..."
    docker run -d \
      --name "$REDIS_CONTAINER" \
      -p "127.0.0.1:${LOCAL_REDIS_PORT}:6379" \
      "$REDIS_IMAGE" >/dev/null
  fi

  local attempt=0
  until docker exec "$REDIS_CONTAINER" redis-cli ping >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [[ "$attempt" -ge 20 ]]; then
      echo "[ERROR] Redis container $REDIS_CONTAINER did not become ready in time." >&2
      exit 1
    fi
    sleep 1
  done
}

echo "[1/5] Ensuring Docker Postgres (${LOCAL_PG_PORT}) & Redis (${LOCAL_REDIS_PORT})..."
ensure_postgres
ensure_redis

echo "[2/5] Running Alembic migrations..."
uv run --no-sync alembic -c apps/backend/alembic.ini upgrade head

echo "[3/5] Checking local MFDS eval corpus..."
if [[ -f "$DEFAULT_CORPUS_JSONL" ]]; then
  uv run --no-sync python scripts/load_local_chat_eval_corpus.py --corpus-path "$DEFAULT_CORPUS_JSONL"
elif [[ -f "$LEGACY_CORPUS_JSONL" ]]; then
  uv run --no-sync python scripts/load_local_chat_eval_corpus.py --corpus-path "$LEGACY_CORPUS_JSONL"
else
  echo "Skipping corpus load ($DEFAULT_CORPUS_JSONL not found)."
fi

if [[ ! -d "$REPO_ROOT/apps/frontend/node_modules" ]]; then
  echo "[4/5] Installing frontend dependencies..."
  pnpm --dir apps/frontend install --frozen-lockfile
else
  echo "[4/5] Frontend dependencies present."
fi

BACKEND_PID=""
FRONTEND_PID=""
CLEANED_UP="0"

terminate_tree() {
  local pid="$1"
  if [[ -z "$pid" ]]; then
    return
  fi
  if command -v pkill >/dev/null 2>&1; then
    pkill -TERM -P "$pid" >/dev/null 2>&1 || true
  fi
  if kill -0 "$pid" >/dev/null 2>&1; then
    kill -TERM "$pid" >/dev/null 2>&1 || true
    local waited=0
    while kill -0 "$pid" >/dev/null 2>&1 && [[ "$waited" -lt 5 ]]; do
      sleep 1
      waited=$((waited + 1))
    done
    if kill -0 "$pid" >/dev/null 2>&1; then
      kill -KILL "$pid" >/dev/null 2>&1 || true
    fi
    wait "$pid" 2>/dev/null || true
  fi
}

cleanup() {
  if [[ "$CLEANED_UP" == "1" ]]; then
    return
  fi
  CLEANED_UP="1"
  echo
  echo "Stopping local Backend & Frontend..."
  terminate_tree "$FRONTEND_PID"
  terminate_tree "$BACKEND_PID"
}

trap cleanup EXIT INT TERM

wait_for_http() {
  local name="$1"
  local url="$2"
  local pid="$3"
  local max_seconds="$4"
  local elapsed=0

  while [[ "$elapsed" -lt "$max_seconds" ]]; do
    if ! kill -0 "$pid" >/dev/null 2>&1; then
      echo "[ERROR] $name exited unexpectedly before becoming ready." >&2
      return 1
    fi
    if curl -fsS -o /dev/null "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done

  echo "[ERROR] Timed out waiting for $name at $url after ${max_seconds}s." >&2
  return 1
}

echo "[5/5] Starting Backend (${BACKEND_HOST}:${BACKEND_PORT}) and Frontend (${FRONTEND_HOST}:${FRONTEND_PORT})..."

uv run --no-sync uvicorn app.main:app --host "$BACKEND_HOST" --port "$BACKEND_PORT" &
BACKEND_PID="$!"

VITE_API_BASE_URL="http://localhost:${BACKEND_PORT}" \
VITE_SIGNUP_TERMS_APPROVED="true" \
VITE_EMAIL_VERIFICATION_ENABLED="false" \
pnpm --dir apps/frontend dev --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" --strictPort &
FRONTEND_PID="$!"

wait_for_http "Backend" "http://${BACKEND_HOST}:${BACKEND_PORT}/api/docs" "$BACKEND_PID" 90
wait_for_http "Frontend" "http://${FRONTEND_HOST}:${FRONTEND_PORT}/" "$FRONTEND_PID" 30

echo
echo "============================================================"
echo " Dosey Local Stack Ready"
echo "  Frontend : http://${FRONTEND_HOST}:${FRONTEND_PORT}"
echo "  Swagger  : http://localhost:${BACKEND_PORT}/api/docs"
echo "  Postgres : 127.0.0.1:${LOCAL_PG_PORT} (${PG_CONTAINER})"
echo "  Redis    : 127.0.0.1:${LOCAL_REDIS_PORT} (${REDIS_CONTAINER})"
echo "  Citation : CHAT_CITATION_RAG_ENABLED=${CHAT_CITATION_RAG_ENABLED}"
echo "  Stop App : Ctrl+C  (DB/Redis containers stop: bash scripts/dev_local.sh --down)"
echo "============================================================"
echo

if [[ "$MODE" == "smoke" ]]; then
  echo "Smoke check passed: Backend and Frontend responded HTTP 200."
  exit 0
fi

while true; do
  if ! kill -0 "$BACKEND_PID" >/dev/null 2>&1; then
    echo "[ERROR] Backend process exited unexpectedly." >&2
    exit 1
  fi
  if ! kill -0 "$FRONTEND_PID" >/dev/null 2>&1; then
    echo "[ERROR] Frontend process exited unexpectedly." >&2
    exit 1
  fi
  sleep 1
done
