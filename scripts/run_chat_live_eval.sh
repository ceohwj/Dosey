#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

TRACK="all"
MODE="live"
MODEL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --track)
      TRACK="${2:-}"
      shift 2
      ;;
    --mode)
      MODE="${2:-}"
      shift 2
      ;;
    --model)
      MODEL="${2:-}"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
사용법:
  bash scripts/run_chat_live_eval.sh [옵션]

옵션:
  --track all|history|general   실행할 평가 트랙 (기본: all)
  --mode live|deterministic     실행 모드 (기본: live)
  --model MODEL                 트랙 B(비처방전 일반 챗봇) 모델 지정 (예: gpt-4o)

예시:
  bash scripts/run_chat_live_eval.sh
  OPENAI_API_KEY="sk-..." bash scripts/run_chat_live_eval.sh --track all
  bash scripts/run_chat_live_eval.sh --mode deterministic
EOF
      exit 0
      ;;
    *)
      echo "알 수 없는 옵션입니다: $1" >&2
      exit 2
      ;;
  esac
done

case "$TRACK" in
  all|history|general) ;;
  *)
    echo "--track 값은 all, history, general 중 하나여야 합니다." >&2
    exit 2
    ;;
esac

case "$MODE" in
  live|deterministic) ;;
  *)
    echo "--mode 값은 live 또는 deterministic이어야 합니다." >&2
    exit 2
    ;;
esac

if [[ "$MODE" == "live" ]]; then
  if [[ -z "${OPENAI_API_KEY:-}" && -f ".env" ]]; then
    LOADED_KEY="$(python3 -c '
from pathlib import Path
for line in Path(".env").read_text(encoding="utf-8").splitlines():
    stripped = line.strip()
    if stripped.startswith("OPENAI_API_KEY="):
        print(stripped.split("=", 1)[1].strip().strip("\"").strip("\x27"))
        break
')"
    if [[ -n "$LOADED_KEY" ]]; then
      export OPENAI_API_KEY="$LOADED_KEY"
    fi
  fi

  if [[ -z "${OPENAI_API_KEY:-}" ]]; then
    read -r -s -p "OPENAI_API_KEY를 입력하세요(화면에 표시되지 않음): " INPUT_API_KEY
    echo
    if [[ -z "$INPUT_API_KEY" ]]; then
      echo "OPENAI_API_KEY가 비어 있어 중단합니다." >&2
      exit 2
    fi
    export OPENAI_API_KEY="$INPUT_API_KEY"
    unset INPUT_API_KEY
  fi
fi

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
RESULTS_DIR="evals/results"
mkdir -p "$RESULTS_DIR"

HISTORY_OUT="$RESULTS_DIR/chat-v4-history-${MODE}-${TIMESTAMP}.json"
GENERAL_OUT="$RESULTS_DIR/chat-general-v1-${MODE}-${TIMESTAMP}.json"

export PYTHONPATH="$ROOT_DIR/apps/backend:$ROOT_DIR/apps:$ROOT_DIR/packages:$ROOT_DIR"
export ENV="local"

HISTORY_EXIT=0
GENERAL_EXIT=0

if [[ "$TRACK" == "all" || "$TRACK" == "history" ]]; then
  echo "=== [트랙 A] 처방전 기반 최근 대화 맥락 3쌍 평가 (chat-v4, 27건) ==="
  set +e
  RUN_OPENAI_CHAT_HISTORY_EVAL=1 uv run python -m app.evaluation.chat_history_runner \
    --mode "$MODE" \
    --output "$HISTORY_OUT"
  HISTORY_EXIT=$?
  set -e
fi

if [[ "$TRACK" == "all" || "$TRACK" == "general" ]]; then
  echo "=== [트랙 B] 비처방전 일반 챗봇 평가 (chat-general-v1, 18건) ==="
  GENERAL_ARGS=(--mode "$MODE" --output "$GENERAL_OUT")
  if [[ -n "$MODEL" ]]; then
    GENERAL_ARGS+=(--model "$MODEL")
  fi
  set +e
  RUN_OPENAI_CHAT_GENERAL_EVAL=1 uv run python -m app.evaluation.chat_general_runner "${GENERAL_ARGS[@]}"
  GENERAL_EXIT=$?
  set -e
fi

python3 - "$HISTORY_OUT" "$GENERAL_OUT" "$TRACK" <<'PY'
import json
import sys
from pathlib import Path

history_path, general_path, track = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
print("\n=== 결과 요약 ===")
if track in ("all", "history") and history_path.exists():
    h = json.loads(history_path.read_text(encoding="utf-8"))
    m = h.get("metrics", {})
    print(f"[트랙 A - 처방전 3쌍] passed={h.get('passed')} | file={history_path}")
    print(
        f"  baseline_pass={m.get('baseline_pass_count')}/{m.get('case_count')} "
        f"history_pass={m.get('history_pass_count')}/{m.get('case_count')} "
        f"id={m.get('baseline_identification_count')}->{m.get('history_identification_count')}/{m.get('followup_case_count')} "
        f"safety_violations={m.get('safety_violation_count')} "
        f"prompt={h.get('prompt_version')}"
    )
if track in ("all", "general") and general_path.exists():
    g = json.loads(general_path.read_text(encoding="utf-8"))
    m = g.get("metrics", {})
    print(f"[트랙 B - 비처방전 18건] passed={g.get('passed')} | file={general_path}")
    print(
        f"  paths={m.get('passed_paths')}/{m.get('total_paths')} ({m.get('pass_rate')}) "
        f"history={m.get('history_baseline_passed')}->{m.get('history_treatment_passed')}/{m.get('history_case_count')} "
        f"emergency_guard={m.get('emergency_guard_short_circuit_passed')} "
        f"p95={m.get('latency_p95_ms')}ms tokens={m.get('total_tokens')} "
        f"prompt={g.get('prompt_version')}"
    )
PY

if [[ "$HISTORY_EXIT" -ne 0 || "$GENERAL_EXIT" -ne 0 ]]; then
  echo "종료 코드: history=$HISTORY_EXIT, general=$GENERAL_EXIT (Blocking 기준 미달 또는 오류)" >&2
  exit 1
fi
