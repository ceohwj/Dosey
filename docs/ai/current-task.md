# 현재 작업 기록

- **현재 상태**: `① 비처방전 로그인 사용자 챗봇 허용` 구현·내부(`dosey_reviewer`) 및 외부 교차(Claude Code `e197562d4b284a688856921d4f99da75`, `BLOCKING` 0건) 검토 반영 완료 (로컬 DB 연동 테스트 미실행 — PostgreSQL 미기동, PR CI 검증 예정)
- **기준 브랜치 / 리비전**: `develop` (`303d021`, PR #22) → 작업 브랜치 `feat/chat-without-prescription`
- **다음 행동**: 커밋·push·`develop` 대상 PR 생성 후 GitHub Actions CI에서 PostgreSQL 마이그레이션·전체 테스트 통과를 확인한다.

## 승인 범위와 경계

- **승인·구현 완료 범위 (2026-12-27)**:
  - `docs/ai/workflow.md`와 `docs/designs/_template/design.md`에 **4관점 사전 검토 규칙·고정 표** 반영(동일 브랜치 유지 승인).
  - `PRD.md`에 ① → ② → ③ 로드맵 우선순위 반영.
  - `chat_session` nullable migration(`928a1b2c3d4e`), Backend 신규 API 2종(`POST /api/v1/chat-sessions`, `GET /api/v1/chat-sessions/latest`), `ChatSessionData` required+nullable, `medications=[]` 전용 프롬프트 3종 분기(`chat-prompt-v6-general` 등), Frontend 일반 복약 상담 UI 구현.
  - 정본 계약(`docs/contracts/current/medication-chat-ai-backend.md`, `docs/contracts/README.md`, `docs/api.md`, `docs/data-schema.md`) 동기화 및 `dosey_reviewer` `BLOCKING`/`HIGH`/`MEDIUM` 지적 해소.
- **미실행(환경 제약)**: 로컬 PostgreSQL(포트 `5432`/`5433`) 미기동으로 DB 연동 `pytest` 및 `alembic upgrade head`/`downgrade` 왕복 검증 미실행.
- **미승인(대기)**: `git commit`, `git push`, PR 생성, 머지, 배포 및 외부 공개 게이트(`PUBLIC_TRACK_F_ENABLED=false`) 해제.

## 로드맵 진행 현황

| 순서 | 항목 | 상태 | 비고 |
|---|---|---|---|
| 완료 | RAG 고도화 PR #17~#21 · 문서 정리 PR #22 · 이슈 `#24`~`#26` | `develop` 머지 완료 | `303d021` 기준 |
| 1순위 | ① 비처방전 로그인 사용자 챗봇 허용 | 구현·1차 독립 검토 수정 완료 | `feat/chat-without-prescription`, DB 연동 테스트 대기 |
| 2순위 | ② 무료 로컬 OCR 3종 + `GPT Vision` 비교·선정 및 엔진 교체 | 대기 | ① 완료 후 착수 |
| 3순위 | ③ 가족 복약 공유·안부 전화 | 장기 백로그 | 현 사이클 구현 제외 |

## 참고 정본

- [비처방전 챗봇 설계서 (`CONTRACT_REQUEST`)](../designs/guide-chat/chat-without-prescription-design.md)
- [비처방전 챗봇 구현 계획](../designs/guide-chat/chat-without-prescription-plan.md)
- [에이전트 운영 절차 (4관점 사전 검토 포함)](./workflow.md)
- [현행 복약 챗봇 Backend–AI Core 계약](../contracts/current/medication-chat-ai-backend.md)
- [현행 Chat 인용 계약](../contracts/current/chat-claim-citation-v1.md)
- [ADR 0004: 복약 Chat RAG 실측 고도화 v1](../adr/0004-chat-rag-measured-slice-selection.md)
