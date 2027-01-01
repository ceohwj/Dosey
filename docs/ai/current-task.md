# 현재 작업 기록

- **현재 상태**: `① 비처방전 챗봇` 및 후속 실측은 **PR #39 (`7454496`)·PR #40 (`c95be2c`)으로 `develop` 머지 완료**. `② 무료 로컬 OCR 3종 + GPT Vision 비교·교체`는 **PR #41 (`feat/ocr-engine-replacement`)**을 열었고, CI `52762883206`에서 발생한 보호된 실행환경 검증 기록 해시 불일치 수정과 `gpt-4o`/`gpt-4o-mini` 종료(`2027-01-14`) 대응 조사·오프라인 mock 검증을 완료해 PR 반영 및 CI 통과 대기 중.
- **기준 브랜치 / 리비전**: `develop` (`c95be2c`, PR #40) → 작업 브랜치 `feat/ocr-engine-replacement` (PR #41)
- **다음 행동**: PR #41 CI 통과를 확인하고 Human Owner 승인을 받아 머지한다. 이후 승인 시 `gpt-6-luna` 등 대체 모델의 파라미터 호환성 반영 및 합성 6장 소규모 실측을 진행한다.

## 승인 범위와 경계

- **완료·머지 범위 (`c95be2c`, PR #39·#40)**:
  - `docs/ai/workflow.md`·`docs/designs/_template/design.md` 4관점 사전 검토 규칙 반영, `PRD.md` 로드맵 우선순위 확정.
  - 비처방전 챗봇(`chat_session` nullable migration `928a1b2c3d4e`, API 2종, `medications=[]` 전용 프롬프트 3종 분기, UI) 및 `gpt-4o` 실측·블라인드 Hold-out 1회 검증(`15/16`, `stale_state 2/2`).
- **이번 브랜치 범위 (`feat/ocr-engine-replacement`, PR #41)**:
  - Phase A: 공통 채점기(`ocr_engine_benchmark.py`), 합성 처방전 6건 제로샷 5개 엔진 비교 리포트(`docs/designs/ocr/ocr-engine-4way-comparison-results.md`), 실험 캐시 정리 완료.
  - Phase B: `packages/ocr_runtime/openai_vision_engine.py`, Backend·Worker `OCR_PROVIDER` 분기(코드·운영 기본 `clova`, 로컬 템플릿 `openai_vision`), `OcrConsentGate` 연결, 정본 문서(`PRD.md`, `docs/ai-pipeline.md`, `docs/technology-stack.md`) 갱신.
  - CI 수정 및 종료 대응: `docs/archive/validation/rag/issue-273/protected-runner-infrastructure-adapter.{json,md}` 해시 갱신(`510df8c8...`), `gpt-4o`/`gpt-4o-mini` 종료(`2027-01-14`) 대체 후보 비교·Guide/Chat/Reranker 의존성 목록 정리 및 오프라인 mock 검증.
- **미실행(환경·비용 제약)**: 로컬 PostgreSQL 미기동으로 DB 연동 테스트는 PR CI에서 실행. 유료 API 호출·신규 모델(`gpt-6-luna` 등) 실측은 미실행.
- **미승인(대기)**: PR #41 머지, 기본 모델 전환 및 신규 모델 실측, 배포, 외부 공개 게이트(`PUBLIC_TRACK_F_ENABLED=false`) 해제, PDF/약봉투 확장 평가.

## 로드맵 진행 현황

| 순서 | 항목 | 상태 | 비고 |
|---|---|---|---|
| 완료 | RAG 고도화 PR #17~#21 · 문서 정리 PR #22 · 이슈 `#24`~`#26` | `develop` 머지 완료 | `303d021` 기준 |
| 완료 | ① 비처방전 챗봇 허용 및 `gpt-4o` 실측 | `develop` 머지 완료 | PR #39 (`7454496`) · PR #40 (`c95be2c`) |
| 진행 중 | ② 무료 로컬 OCR 3종 + `GPT Vision` 비교·교체 | Phase A 완료 · Phase B 구현·PR 준비 | **`GPT Vision (gpt-4o)` 선정**, `CLOVA OCR` 폴백 유지 |
| 3순위 | ③ 가족 복약 공유·안부 전화 | 장기 백로그 | 현 사이클 구현 제외 |

## 참고 정본

- [OCR 엔진 4종 제로샷 공정 비교 결과](../designs/ocr/ocr-engine-4way-comparison-results.md)
- [비처방전·3쌍 대화 맥락 `gpt-4o` 실측 결과](../designs/guide-chat/chat-general-and-history-live-results.md)
- [에이전트 운영 절차 (4관점 사전 검토 포함)](./workflow.md)
- [AI 파이프라인](../ai-pipeline.md) · [기술 스택](../technology-stack.md)
