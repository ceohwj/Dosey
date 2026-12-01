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

## GitHub PR 및 Markdown(`.md`) 문서 작성 규칙

- GitHub PR 제목·본문과 저장소의 `.md` 문서(신규·수정)는 항상 한국어로 작성한다. 코드, 명령어, 파일명, 고유명사만 원어로 둔다.
- 결론을 먼저 쓰고 표·개조식 중심의 짧은 완결문으로 작성하며, 3단계 이상 흐름이나 구조는 Mermaid 그림을 포함한다.
- 전문 용어와 약어는 첫 등장에서 쉬운 한국어 뜻으로 풀어 쓰고, 영문으로 먼저 올린 뒤 고치지 않고 처음부터 한국어 기준으로 작성한다.

This file is a thin entry point to the shared policies, not a duplicate product specification or an approval authority.
