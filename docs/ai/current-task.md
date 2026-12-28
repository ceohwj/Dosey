# 현재 작업 기록

- **현재 상태**: `① 비처방전 로그인 사용자 챗봇 허용`은 **PR #39 (`7454496`)로 `develop` 머지 완료**. 후속 `gpt-4o` 실측(Track A `chat-v4` 113회 + Track B Validation 재실측 `21/21` + Blind Hold-out 1회 `15/16`) 및 `GENERAL_CHAT_SYSTEM_INSTRUCTIONS` 1줄 보완 결과를 정리해 `develop` 대상 PR 생성 대기 중.
- **기준 브랜치 / 리비전**: `develop` (`7454496`, PR #39) → 작업 브랜치 `eval/chat-general-and-history-eval` (`391d10e` 기반)
- **다음 행동**: 실측 결과 문서·프롬프트 보완 커밋을 push해 `develop` 대상 PR을 생성하고 CI를 확인한다. PR 머지 후 2순위(`② 무료 로컬 OCR 3종 + GPT Vision 비교·선정 및 엔진 교체`)로 착수한다.

## 승인 범위와 경계

- **완료·머지 범위 (`7454496`, PR #39)**:
  - `docs/ai/workflow.md`·`docs/designs/_template/design.md` 4관점 사전 검토 규칙 반영, `PRD.md` 로드맵 우선순위 확정.
  - `chat_session` nullable migration(`928a1b2c3d4e`), Backend 신규 API 2종, `medications=[]` 전용 프롬프트 3종 분기, Frontend 일반 복약 상담 UI 및 GitHub Actions CI 12건 통과.
- **이번 브랜치 범위 (`eval/chat-general-and-history-eval`)**:
  - `391d10e`: 비처방전 구어체 합성 평가셋(`chat-general-no-prescription-eval-v1.json`), 실행기(`chat_general_runner.py`), 통합 스크립트(`scripts/run_chat_live_eval.sh`, `scripts/set_openai_key.sh`).
  - 후속 보완·실측: `GENERAL_CHAT_SYSTEM_INSTRUCTIONS` 불확실 과거 이력 1줄 추가(`prompt_sha256: 58ba67a54bfb`, `chat-prompt-v6` 무변경), 강등된 Validation 재실측 `21/21`, 격리 Blind Hold-out 1회 실측 `15/16`(`stale_state 2/2`, `followup` 1건 미달 관찰), 결과 문서 작성.
- **미실행(환경 제약)**: 로컬 PostgreSQL(포트 `5432`/`5433`) 미기동으로 DB 연동 테스트는 PR CI에서 실행.
- **미승인(대기)**: PR 머지, 배포, `chat-prompt-v6` 수정, `blind-history-3pair-followup` 원문 열람·재튜닝, 외부 공개 게이트(`PUBLIC_TRACK_F_ENABLED=false`) 해제.

## 로드맵 진행 현황

| 순서 | 항목 | 상태 | 비고 |
|---|---|---|---|
| 완료 | RAG 고도화 PR #17~#21 · 문서 정리 PR #22 · 이슈 `#24`~`#26` | `develop` 머지 완료 | `303d021` 기준 |
| 완료 | ① 비처방전 로그인 사용자 챗봇 허용 | `develop` 머지 완료 | PR #39 (`7454496`) |
| 진행 중 | ① 후속 `gpt-4o` 실측 (Track A/B · Blind Hold-out) | 실측 완료 · PR 준비 | [실측 결과 문서](../designs/guide-chat/chat-general-and-history-live-results.md) |
| 2순위 | ② 무료 로컬 OCR 3종 + `GPT Vision` 비교·선정 및 엔진 교체 | 대기 | 현 PR 정리 후 착수 |
| 3순위 | ③ 가족 복약 공유·안부 전화 | 장기 백로그 | 현 사이클 구현 제외 |

## 참고 정본

- [비처방전·3쌍 대화 맥락 `gpt-4o` 실측 결과](../designs/guide-chat/chat-general-and-history-live-results.md)
- [비처방전 챗봇 설계서 (`CONTRACT_REQUEST`)](../designs/guide-chat/chat-without-prescription-design.md)
- [비처방전 챗봇 구현 계획](../designs/guide-chat/chat-without-prescription-plan.md)
- [에이전트 운영 절차 (4관점 사전 검토 포함)](./workflow.md)
- [현행 복약 챗봇 Backend–AI Core 계약](../contracts/current/medication-chat-ai-backend.md)
- [현행 Chat 인용 계약](../contracts/current/chat-claim-citation-v1.md)
- [ADR 0004: 복약 Chat RAG 실측 고도화 v1](../adr/0004-chat-rag-measured-slice-selection.md)
