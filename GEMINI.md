# Dosey: Antigravity workspace entry point

Follow `AGENTS.md` as the repository authority, and read `SECURITY.md`, `docs/privacy-safety.md`, `docs/ai/workflow.md`, and `docs/ai/task-template.md` for affected work.

## Role-based model routing

Use the Dosey subagents in `.agents/agents/`; each reads its role from `.codex/agents/*.toml` and sets a fallback model tier. The Human Owner requests the specific models below: when spawning `/teamwork` workers or subagents for Dosey tasks, always set the model explicitly (`agy` 1.6.2 or later), and use the tier only when a name cannot be set. The IDs below are for `agy --model`. The `Model` argument of `invoke_subagent` rejects them and takes the display name instead, for example `Gemini Neon (Medium)` for `gemini-4-neon-medium`; the full mapping is in `docs/ai/model-routing.md`. The routing basis is `docs/ai/model-routing.md`:

- **Main Coordinator (Integrator)**: `gemini-4-neon-medium` (or `Orchestrator (Neon)`) for routine work; escalate to `gemini-4-carbon-medium` / `Orchestrator (Carbon)` for large architecture design, `/goal` long-horizon runs, or multi-domain `/teamwork` swarms
- **Explore / Writer (`dosey_explore`, `dosey_writer`)**: Gemini 4 Neon (`gemini-4-neon-low` / `gemini-4-neon-medium`, or `inherit` subagent tier)
- **Implementation lanes (`dosey_executor`, `dosey_frontend`, `dosey_backend`, `dosey_llm`, `dosey_ocr`, `dosey_rag`)**: Gemini 4 Neon (`gemini-4-neon-medium`, or `inherit` subagent tier; escalate to `gemini-4-neon-high` only for complex multi-file refactors/debugging)
- **Integration Verification (`dosey_integration_verifier`)**: Gemini 4 Neon (`gemini-4-neon-medium`, or `inherit` subagent tier)
- **Internal Review (`dosey_reviewer`)**: Gemini 4 Neon (`gemini-4-neon-high`, or `pro` subagent tier) for routine changes; escalate to Gemini 4 Carbon (`gemini-4-carbon-high`) for security, auth, medical safety, shared contract, or DB migration reviews
- **Fallback models**: use these only after Human Owner confirmation, and record the actual model and reason in the result. If only Neon is temporarily unavailable, use Gemini Helium (`gemini-helium-low` / `gemini-helium-medium`) for explore, writer, and implementation lanes and Gemini 4 Carbon (`gemini-4-carbon-medium` / `gemini-4-carbon-high`) for verification and review. If neither Codex nor Claude Code can review, run the final review in a new session with `gemini-4-carbon-high`; this does not count as a cross-tool review. If the Gemini quota is exhausted, hand off to another tool instead of switching models. See `docs/ai/model-routing.md`

Keep file ownership disjoint across concurrent workers, bound auto-repair loops (max 2–3 cycles), and stop for Human Owner decisions on shared contracts, DB migrations, privacy/medical safety, merge, or release.

## GitHub PR 및 Markdown(`.md`) 문서 작성 규칙

- GitHub PR 제목·본문과 저장소의 `.md` 문서(신규·수정)는 항상 한국어로 작성한다. 코드, 명령어, 파일명, 고유명사만 원어로 둔다.
- 결론을 먼저 쓰고 표·개조식 중심의 짧은 완결문으로 작성하며, 3단계 이상 흐름이나 구조는 Mermaid 그림을 포함한다.
- 전문 용어와 약어는 첫 등장에서 쉬운 한국어 뜻으로 풀어 쓰고, 영문으로 먼저 올린 뒤 고치지 않고 처음부터 한국어 기준으로 작성한다.

## 설계 · 코드 · 평가 검수 원칙

- 사용자가 낯설 수 있는 개념·구조·선택지는 구현 전에 먼저 물어보고 확인한 뒤 간결하게 설계한다.
- 과도한 추상화, 불필요한 래퍼, 유지보수하기 어려운 복잡한 구조는 빼고 실무에서 널리 쓰는 단순하고 읽기 쉬운 코드로 작성한다.
- 평가 기준, 실험 설계, 합성 질의, 정답셋(Gold Dataset), 결과 검증 자료는 코드 안에 숨기지 않고 사용자가 직접 열어 보고 검수할 수 있는 형태(표·CSV·JSONL·Markdown)로 먼저 제시한다.
- 규칙·프롬프트 조정에 쓴 데이터와 최종 성능 평가 데이터(Hold-out)를 분리해 과적합을 방지한다.

## 임시·중복 문서 재발 방지 규칙

- `outputs/`, `.omx/`, `.omc/`, `.superpowers/`, `docs/superpowers/` 경로의 로컬 작업 산출물을 Git에 추적(`git add -f` 포함)하거나 커밋하지 않는다.
- 기존 정본 문서(`README.md`, `PRD.md`, `docs/architecture.md`, `docs/ai-pipeline.md`, `docs/adr/`, `docs/failures/`)와 겹치는 별도 요약·복제 문서를 새로 만들지 않고 기존 정본 문서를 직접 갱신한다.
- 새 설계나 구현 계획을 남길 때는 `docs/designs/_template/` 형식을 따라 `docs/designs/<도메인>/` 아래에 정리한다.

This file is a thin entry point to the shared policies, not a duplicate product specification or an approval authority.
