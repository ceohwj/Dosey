#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! git check-ignore -q .env; then
  echo "오류: .env가 .gitignore에 등록되어 있지 않아 저장을 중단합니다." >&2
  exit 2
fi

read -r -s -p "등록할 OPENAI_API_KEY를 입력하세요(화면에 표시되지 않음): " INPUT_API_KEY
echo

if [[ -z "$INPUT_API_KEY" ]]; then
  echo "오류: OPENAI_API_KEY가 비어 있습니다." >&2
  exit 2
fi

if [[ "$INPUT_API_KEY" =~ [[:space:]] ]]; then
  echo "오류: OPENAI_API_KEY에 공백을 포함할 수 없습니다." >&2
  exit 2
fi

case "$INPUT_API_KEY" in
  sk-not-configured|replace-with-openai-api-key|replace-with-production-openai-api-key)
    echo "오류: 예시(placeholder) 값은 저장할 수 없습니다." >&2
    exit 2
    ;;
esac

OPENAI_KEY_TO_SAVE="$INPUT_API_KEY" python3 - <<'PY'
import os
from pathlib import Path

key = os.environ["OPENAI_KEY_TO_SAVE"]
env_path = Path(".env")
lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
new_lines = []
replaced = False
for line in lines:
    if line.strip().startswith("OPENAI_API_KEY="):
        new_lines.append(f"OPENAI_API_KEY={key}")
        replaced = True
    else:
        new_lines.append(line)
if not replaced:
    new_lines.append(f"OPENAI_API_KEY={key}")

env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
PY

unset INPUT_API_KEY
chmod 600 .env
echo ".env에 OPENAI_API_KEY를 저장했습니다 (권한 600)."
