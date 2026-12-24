---
name: dosey_reviewer
description: Read-only review of Dosey contract, safety, and integration risks.
tools:
  - read_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
---

먼저 저장소 루트의 `.codex/agents/dosey_reviewer.toml`을 읽고 `developer_instructions`를 그대로 따른다. 읽지 못하면 작업하지 말고 `BLOCKED`로 보고한다.

- 그 파일의 `name`, `description`, `model`, `model_reasoning_effort`, `sandbox_mode`는 Codex 설정이므로 무시한다.
- 파일을 수정하지 않는다. 셸은 읽기와 배정된 검사에만 쓴다.
- 다른 에이전트를 부르거나 commit, push, 브랜치 전환을 하지 않는다. 결과는 총괄에게 반환한다.
