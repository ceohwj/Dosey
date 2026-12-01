# Dosey: Antigravity workspace entry point

Follow `AGENTS.md` as the repository authority, and read `SECURITY.md`, `docs/privacy-safety.md`, `docs/ai/workflow.md`, and `docs/ai/task-template.md` for affected work.

## Role-based model routing

When spawning Antigravity `/teamwork` (Swarm) workers or subagents for Dosey tasks, apply the 3-tier Gemini 4 routing in `docs/ai/model-routing.md`:

- **Main Coordinator (Integrator)**: `gemini-4-neon-medium` (or `Orchestrator (Neon)`) for routine work; escalate to `gemini-4-carbon-medium` / `Orchestrator (Carbon)` for large architecture design, `/goal` long-horizon runs, or multi-domain `/teamwork` swarms
- **Explore / Writer (`dosey_explore`, `dosey_writer`)**: Gemini 4 Hydrogen (`gemini-4-hydrogen-low` / `gemini-4-hydrogen-medium`, or `flash` subagent tier)
- **Implementation lanes (`dosey_executor`, `dosey_frontend`, `dosey_backend`, `dosey_llm`, `dosey_ocr`, `dosey_rag`)**: Gemini 4 Neon (`gemini-4-neon-medium`, or `inherit` subagent tier; escalate to `gemini-4-neon-high` only for complex multi-file refactors/debugging)
- **Integration Verification (`dosey_integration_verifier`)**: Gemini 4 Neon (`gemini-4-neon-high`, or `pro` subagent tier)
- **Internal Review (`dosey_reviewer`)**: Gemini 4 Neon (`gemini-4-neon-high`, or `pro` subagent tier) for routine changes; escalate to Gemini 4 Carbon (`gemini-4-carbon-medium`, or `high` for critical audits) for security, auth, medical safety, shared contract, or DB migration reviews

Keep file ownership disjoint across concurrent workers, bound auto-repair loops (max 2–3 cycles), and stop for Human Owner decisions on shared contracts, DB migrations, privacy/medical safety, merge, or release.

## GitHub PR 작성 규칙

- PR 제목과 본문은 항상 한국어로 작성한다. 코드, 명령어, 파일명, 고유명사만 원어로 둔다.
- PR 본문은 결론 우선, 표·개조식 중심, 짧은 완결문, 3단계 이상 흐름은 Mermaid 그림 포함 형식을 따른다.
- PR을 만들 때 영문으로 먼저 올린 뒤 수정하지 않고, 처음부터 한국어 기준으로 작성한다.

This file is a thin entry point to the shared policies, not a duplicate product specification or an approval authority.
