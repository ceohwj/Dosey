# Codex · Claude Code · Antigravity 역할·모델 설정과 검증 범위

Codex 설정 정본은 `.codex/config.toml`과 `.codex/agents/*.toml`이며, Antigravity 진입점은 [GEMINI.md](../../GEMINI.md)다. 역할 책임의 정본은 `.codex/agents/*.toml` 하나이고, `.claude/agents/*.md`와 `.agents/agents/*.md`는 도구별 모델·권한만 담아 정본을 읽게 하는 연결 파일이다. 운영 절차는 [workflow](workflow.md), 작업 입력/결과는 [task-template](task-template.md), 공통 권한은 [AGENTS](../../AGENTS.md)를 따른다. 이 문서는 설정을 실행하거나 모델 선택을 덮어쓰지 않는다.

## Codex 모델 배분

| 역할 | 설정 모델 | reasoning | 작업 |
|---|---|---|---|
| 프로젝트 main 기본값 | `gpt-6.2-sol` | `medium` | Integrator·작은 직접 작업 |
| `dosey_explore` | `gpt-6.2-sol` | `low` | bounded 조사 |
| `dosey_writer` | `gpt-6.2-sol` | `medium` | 확정 사실 문서화 |
| `dosey_executor` | `gpt-6.2-sol` | `medium` | 일반·혼합 구현 |
| `dosey_frontend` | `gpt-6.2-sol` | `medium` | UI·상태·API 소비 |
| `dosey_backend` | `gpt-6.2-sol` | `medium` | API·Service/Repository·Job 연결 |
| `dosey_llm` | `gpt-6.2-sol` | `medium` | Guide/Chat 생성·검증 |
| `dosey_ocr` | `gpt-6.2-sol` | `medium` | 인식·정규화·구조화 |
| `dosey_rag` | `gpt-6.2-sol` | `medium` | Source·검색·evidence/citation·평가 |
| `dosey_integration_verifier` | `gpt-6.2-sol` | `medium` | 계층 간 독립 검증 |
| `dosey_reviewer` | `gpt-6.3-astra` | `high` | 중요한 변경의 내부 독립 검토 |

2026-11-23 Human Owner 지시로 Codex 로컬 카탈로그(`~/.codex/models_cache.json`)에서 `gpt-6.2-sol` 및 지원 reasoning 값을 확인하고, 기존 `gpt-6.1-sol`을 사용하던 5개 역할(main 기본값·explore·writer·integration_verifier·reviewer)만 `gpt-6.2-sol`로 교체했다. 구현 6개 역할의 `gpt-6.1-terra`와 기존 reasoning·sandbox/권한·역할 지침은 그대로 유지했다. (2026-11-05 최초 6.1 Sol/Terra 배분 이력은 보존하며, 전역 Codex/OMX와 서비스 LLM 모델은 바꾸지 않는다.)

2026-12-24 Human Owner 지시로 구현 6개 역할도 `gpt-6.1-terra`에서 `gpt-6.2-sol`로 바꿨다. reasoning `medium`과 역할 지침은 유지했다. 같은 날 `dosey_reviewer`는 `gpt-6.3-astra`/`high`로 바꿨다. 대형 아키텍처 설계처럼 어려운 작업에서만 총괄을 `codex -m gpt-6.3-astra`로 시작한다.

## Claude Code 모델 배분

Claude Code는 GPT 모델을 실행하지 않으므로 같은 급의 Claude 모델로 맞추고 추론 수준은 Codex와 같은 값을 쓴다. `gpt-6.2-sol`은 `claude-opus-5-6`에 대응한다. `gpt-6.3-astra`를 쓰는 `dosey_reviewer`도 Human Owner의 5.6 고정 지시에 따라 `claude-opus-5-6`/`high`를 쓴다. 이는 역할 배분 기준이며 두 회사 모델의 성능이 같다는 뜻은 아니다. 설정 정본은 `.claude/agents/*.md`다.

| 역할 | `model` | `effort` | 도구 |
|---|---|---|---|
| `dosey_explore` | `claude-opus-5-6` | `low` | 읽기·셸 |
| `dosey_writer` | `claude-opus-5-6` | `medium` | 읽기·셸·편집 |
| `dosey_executor`, `dosey_frontend`, `dosey_backend`, `dosey_llm`, `dosey_ocr`, `dosey_rag` | `claude-opus-5-6` | `medium` | 읽기·셸·편집 |
| `dosey_integration_verifier` | `claude-opus-5-6` | `medium` | 읽기·셸 |
| `dosey_reviewer` | `claude-opus-5-6` | `high` | 읽기·셸 |

- 총괄(main)은 `claude-opus-5-6`/`medium`이 Codex 기본값에 대응한다. 사용자의 세션 설정을 덮어쓰지 않도록 프로젝트 설정으로 고정하지 않으며, 시작할 때 `claude --model claude-opus-5-6 --effort medium`으로 고른다.
- 역할을 부를 때 `model`을 따로 지정하면 파일 설정보다 우선하므로 지정하지 않는다. `CLAUDE_CODE_EFFORT_LEVEL` 환경 변수는 파일의 `effort`보다 우선한다.
- 별칭(`opus`, `sonnet`)은 부모 세션이나 시점에 따라 버전이 달라지므로 5.6 모델 ID로 고정했다. 새 버전으로 올릴 때는 역할 파일과 이 표를 함께 바꾼다.
- 읽기 역할도 diff 확인을 위해 셸을 쓴다. 편집 도구가 없을 뿐 OS 수준의 읽기 전용은 아니므로 검토 전후 `git status --short`와 파일 hash를 비교한다.

## Antigravity 역할별 모델 배분

Antigravity는 이 문서의 기준에 따라 `/teamwork` 워커의 `model` 핀과 `invoke_subagent` 모델을 역할별로 배정한다. 아래 표의 모델 ID는 `agy --model`에 쓰는 값이다. 총괄이 `invoke_subagent`로 역할을 부를 때는 `Model` 인자에 모델 ID가 아니라 **표시 이름**을 넣는다. 모델 ID를 넣으면 호출이 거부된다. 두 이름의 대응은 역할 표 아래에 있다. 이름에 추론 수준이 들어 있다. 이 방식은 `agy` 1.6.2 이상, 개인 Google 계정, Gemini로 실행한 총괄에서만 지원한다. `.agents/agents/*.md`의 `model`은 문서상 `inherit`, `flash`, `pro`만 받으므로 이름을 지정하지 못할 때 쓰는 예비 등급이다. 예비 등급으로 실행하면 표의 모델과 추론 수준이 보장되지 않으므로 결과에 실제 모델을 기록한다. 총괄은 `gemini-4-neon-medium`으로 시작한다. 공식 문서상 [신뢰하지 않은 폴더](https://antigravity.google/docs/workspace-trust/)에서는 프로젝트 역할을 불러오지 않는다. Human Owner가 폴더 신뢰를 결정하고, 시작 후 `/agents`에서 `dosey_*`가 보이는지 확인한다. 보이지 않으면 [역할 전달](workflow.md#역할-전달)의 문장을 쓴다. 기본 모델은 Codex의 `gpt-6.2-sol`에 대응하는 Neon이고 추론 수준도 Codex와 같은 값을 쓴다. Codex의 `gpt-6.3-astra`에 대응하는 Carbon은 고위험 검토와 대형 설계·지휘에, Helium은 아래 예비 모델로만 쓴다.

| 역할 그룹 | 해당 역할 | 모델 ID | 예비 등급 | 작업 |
|---|---|---|---|---|
| **탐색** | `dosey_explore` | `gemini-4-neon-low` | `inherit` | bounded 조사 (read-only, 초고속) |
| **문서** | `dosey_writer` | `gemini-4-neon-medium` | `inherit` | 확정 사실 문서화 |
| **구현** | `dosey_executor`, `dosey_frontend`, `dosey_backend`, `dosey_llm`, `dosey_ocr`, `dosey_rag` | `gemini-4-neon-medium` | `inherit` | 일상 도메인·혼합 구현 (다중 파일 난제만 `neon-high` 승격) |
| **통합 검증** | `dosey_integration_verifier` | `gemini-4-neon-medium` | `inherit` | 계층 간 독립 검증 (read-only) |
| **내부 리뷰** | `dosey_reviewer` | `gemini-4-neon-high` (고위험 변경은 `gemini-4-carbon-high`) | `pro` | 일반 변경 내부 검토(`neon-high`), 보안·인증·의료 안전·공유 계약·DB 마이그레이션 감사(`carbon-high`) |

| 모델 ID (`agy --model`) | 표시 이름 (`invoke_subagent`의 `Model`) |
|---|---|
| `gemini-4-neon-low` | `Gemini Neon (Low)` |
| `gemini-4-neon-medium` | `Gemini Neon (Medium)` |
| `gemini-4-neon-high` | `Gemini Neon (High)` |
| `gemini-4-carbon-medium` | `Gemini Carbon (Medium)` |
| `gemini-4-carbon-high` | `Gemini Carbon (High)` |
| `gemini-helium-low` | `Gemini Helium (Low)` |
| `gemini-helium-medium` | `Gemini Helium (Medium)` |

`/teamwork`의 `model` 핀이 어느 이름을 받는지는 확인하지 않았다. 거부되면 다른 쪽 이름을 쓴다.

- 메인 코디네이터(Integrator)는 일상 개발·소규모 병렬 작업에서는 `gemini-4-neon-medium`(또는 `Orchestrator (Neon)`)을 기본으로 사용하고, 대형 아키텍처 설계·`/goal` 장기 자율 완주·다중 도메인 대규모 `/teamwork` 지휘에서만 `gemini-4-carbon-medium` / `Orchestrator (Carbon)`으로 승격하는 샌드위치 전략(설계·지휘 Carbon -> 구현 Neon -> 고위험 감사 Carbon)을 사용한다.
- `Carbon`은 공유 쿼터 소모와 응답 지연이 크므로 상시 고정하지 않고 고난도·고위험 지점에만 선택적으로 투입한다.
- 이 표는 승인된 모델 라우팅 기준이며, 실행 검증이나 테스트 PASS 증거를 대신하지 않는다.

현재 main의 UI/CLI/profile 선택이나 이미 실행한 에이전트의 모델을 소급 변경하지 않는다. 프로젝트 main 기본값은 이후 해당 설정을 로드하는 실행에 적용된다. 2026-11-18에 이전 배정을 기록할 때는 App의 Dosey 역할 도구 정의에서 구현 Terra/검수 Sol 6.1 배분이 노출된 것을 확인했다. 2026-12-24에 바꾼 배정이 App에 노출되는지는 확인하지 않았다. 도구 정의·TOML 로딩과 실제 provider 모델 실행 기록은 구분하며 이 표 자체는 실행 증거가 아니다.

## 예비 모델

기본 모델을 쓸 수 없을 때만 적용한다. 바꿀 때마다 Human Owner의 확인을 받고 실제로 쓴 모델과 이유를 결과에 기록한다. 추론 수준은 따로 적지 않으면 원래 역할과 같은 값을 쓴다.

| 상황 | Antigravity | Claude Code |
|---|---|---|
| 다른 두 도구를 모두 쓸 수 없을 때의 최종 검토 | 새 세션에서 `gemini-4-carbon-high` | 새 세션에서 `claude-fable-5-2`/`high`. 추가 크레딧을 쓰지 않으면 `claude-opus-5-6`/`high` |
| 기본 모델만 일시 장애일 때의 조사·문서·구현 | Helium (`gemini-helium-low`, `gemini-helium-medium`) | `claude-sonnet-5-6` |
| 기본 모델만 일시 장애일 때의 통합 검증·검토 | Carbon (`gemini-4-carbon-medium`, `gemini-4-carbon-high`) | `claude-fable-5-2`. 추가 크레딧을 쓰지 않으면 복구를 기다리거나 인계한다 |
| 도구의 사용량이 떨어졌을 때 | 다른 도구로 [인계](workflow.md#총괄-교대와-인계) | 다른 도구로 인계 |

- 구현과 검토가 같은 모델이면 같은 실수를 놓칠 수 있어 최종 검토에는 다른 모델을 우선한다. 같은 회사의 모델은 비슷한 약점을 공유할 수 있으므로 교차 도구 검토로 세지 않는다. 기록과 고위험 변경의 처리는 [교차 도구 최종 검토](workflow.md#교차-도구-최종-검토)를 따른다.
- [공식 문서](https://antigravity.google/docs/models/)는 Carbon이 Gemini 공유 사용량에 포함된다고 설명한다. 사용량이 떨어지면 Neon의 대체 모델도 함께 막힐 수 있으므로 모델을 바꾸지 않고 인계한다.
- Codex는 구현에 `gpt-6.2-sol`, 검토에 `gpt-6.3-astra`를 써서 이미 모델이 다르므로 별도 예비 모델을 두지 않는다.
- Claude Code에서는 `claude --agent dosey_reviewer --model claude-fable-5-2 --effort high`처럼 지정한다. Fable의 추가 크레딧 사용은 Human Owner가 결정한다.

## 역할과 권한

도메인은 전문성 기준이며 영구 디렉터리 소유권이 아니다. 메인 Integrator가 겹치지 않는 파일·선행 계약·검증을 지정해 준비된 작업만 병렬 실행한다. 현재 host 동시 실행 한도를 따른다. 작은 작업은 직접 처리하며 역할별 팀을 상시 띄우지 않는다.

탐색·review·통합 verifier의 지침은 read-only이고 구현·writer는 지정 파일 수정이다. 기존 역할 파일의 sandbox_mode 선언은 보존했다. 현재 공식 문서는 역할이 부모의 sandbox·승인·provider·MCP를 상속한다고 설명하므로, 파일의 sandbox_mode나 read-only 문구만으로 별도 OS 격리가 보장된다고 주장하지 않는다. 부모 세션의 실제 정책과 tool 권한을 확인한다. 전역 Codex, Claude, OMX Team 설정이나 서비스 LLM 모델은 변경하지 않는다.

## 외부 도구

Claude Code는 Codex 내부 역할의 model로 등록하지 않았다. Claude Code가 구현하지 않은 변경은 Integrator가 `scripts/claude_review.py`로 선택한 packet에 대한 외부 검토를 요청한다. 명령·자료 범위·로그인·결과·실패 처리는 workflow에 있다. 내부 reviewer는 빠른 검토/외부 검토 불가 시 명시적인 대안이며 외부 검토를 실행한 것처럼 기록하지 않는다.

어느 도구가 총괄이든 나머지 두 도구를 CLI로 호출할 수 있다. 규칙과 조합별 명령은 [총괄의 다른 도구 CLI 호출](workflow.md#총괄의-다른-도구-cli-호출)에 있다. 호출할 때도 위 배분표의 모델과 추론 수준을 쓴다. 로그인 wrapper·새 MCP나 framework는 구성하지 않는다. 각 도구에 별도 공통 규칙을 복제하지 않고 CLAUDE.md 등의 진입점과 task 계약으로 연결한다.

## 증거와 한계

- 2026-12-24에 `agy models`(1.6.3)에서 이 문서의 Gemini 모델 이름이 모두 나오는 것을 확인했다. 하위 에이전트의 모델 이름 지정은 [1.6.2 변경 기록](https://antigravity.google/docs/changelog/)에서 확인했다. 2026-12-25에 1.6.4에서 `invoke_subagent`를 실행해 `gemini-4-neon-low`는 거부되고 `Gemini Neon (Low)`는 응답하는 것을 확인했다. `dosey_*` 역할로 실행한 것은 아니다. Claude Code 2.1.355에서 `dosey_explore`와 `dosey_backend`를 메인 에이전트와 하위 에이전트로 한 번씩 실행해 각각 Opus 5.6, Sonnet 5.6으로 동작하고 정본 TOML을 읽는 것을 확인했다. 이후 구현 역할을 Opus 5.6으로 바꾸고 `dosey_backend`를 메인 에이전트로 다시 실행해 `claude-opus-5-6`을 확인했다. Codex CLI에서는 `gpt-6.3-astra`/`high`와 `gpt-6.2-sol`/`medium` 설정으로 실행해 응답을 확인했다(2026-12-26, 0.177.3). `dosey_*` 역할로 실행한 것은 아니다. 예비 모델 중 `claude-sonnet-5-6`은 `dosey_backend`에 지정해 실행을 확인했다. `claude-fable-5-2`는 추가 크레딧이 필요하다는 오류로 실행하지 못했고, Helium은 모델 목록에서만 확인했다. `gemini-4-carbon-high`는 2026-12-25에 검토 실행으로 응답을 확인했다. Antigravity는 `gemini-4-neon-high`를 지정한 `plan` 모드의 비대화형 호출로 응답을 확인했다. 나머지 8개 역할의 실행과 `effort` 적용은 확인하지 않았다. Antigravity 연결 파일은 필드만 공식 문서와 대조했고, `agy agents` 목록에는 나오지 않아 로딩은 미확인이다.
- 이전 문서의 2026-09-24 CLI 0.156.1 환경에서 dosey_explore를 실행해 Luna/low를 관찰한 기록은 과거 증거다. 새 다섯 역할의 현재 실행 검증으로 재사용하지 않는다.
- 2026-11-18 기록에서 설치 CLI는 Codex 0.163.0, Claude Code 2.1.301이었다. 버전 정보는 실제 모델 실행이나 권한 검증을 대신하지 않는다.
- `codex debug prompt-input`에서 새 다섯 이름이 모두 발견됨을 확인했다(모델 추론 없음). TOML 10개 구문·이름/경로 참조와 main 설정 보존을 확인했다. 이 결과는 각 역할의 실제 모델 실행이나 병렬 구현 품질을 검증한 것이 아니다.
- Claude 로그인은 sandbox 밖의 기존 인증에서 유효했고, 합성 덧셈 회귀 packet의 실제 CLI 검토가 구조화된 지적을 반환했다. 이어 Human Owner가 명시 승인한 선택 파일 packet 검토도 보고서를 반환했다. 지적 처리·최종 회귀 결과는 해당 task의 보고와 `outputs/claude-reviews/` metadata에 구분해서 기록한다. 실제 CLI 성공도 테스트 실행·공개 승인 증거가 아니다.
- 이미 열린 App 대화는 기존 역할 목록을 유지할 수 있다. 새 작업/세션에서 다섯 이름이 도구에 노출되는지 확인해야 한다. 설정 로딩이 실패하면 일반 executor로 task를 처리하면서 정확한 gap을 보고한다.

## 참고

- [공식 Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- [공식 Claude CLI](https://code.claude.com/docs/en/cli-reference)
- [공식 Claude Code subagents](https://code.claude.com/docs/en/sub-agents)
- [공식 Antigravity subagents](https://antigravity.google/docs/subagents/)
- [PRD](../../PRD.md): 개인 프로젝트 목표; 새 역할 추가 자체를 포트폴리오 성과로 취급하지 않는다.
