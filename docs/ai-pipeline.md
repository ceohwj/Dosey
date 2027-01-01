# AI 파이프라인

## 상태 표기

- **MVP 구현**: 현재 Backend 실행 경로에 연결되어 테스트 가능한 기능
- **골격만 존재**: 디렉터리·진입점만 있고 실제 작업 처리에는 연결되지 않은 영역
- **Schema-only**: DB 모델과 migration만 존재하고 repository·service·API에는 연결되지 않은 영역
- **Approved target — Not implemented**: 계약은 승인됐지만 코드·migration·OpenAPI·자동 테스트가 아직 현재 실행 경로를 증명하지 않는 기능
- **Proposed**: 아직 승인되지 않아 구현 기준으로 사용할 수 없는 제안

## 현재 MVP 파이프라인

### OCR — MVP 구현

- 진입점: `POST /api/v1/documents/{document_id}/ocr-jobs`
- 구현: 접수 `apps/backend/app/services/ocr.py`, Worker `apps/ai_worker/tasks/ocr/handler.py`·`apps/ai_worker/core/runtime_assembly.py`, 공용 OCR 엔진 `packages/ocr_runtime/openai_vision_engine.py`(`OCR_PROVIDER=openai_vision`, `gpt-4o`, `ocr-vision-prompt-v1`, `store=False`, PNG/JPEG 지원, `source_location=None`, `OcrConsentGate` 필수) 및 코드 기본 폴백 `packages/ocr_runtime/clova_engine.py`(`OCR_PROVIDER=clova`)
- 처리: 문서 소유권 확인 → Job·Outbox transaction commit → `202 Accepted` → Outbox Publisher → Redis Stream → Worker lease 획득 → 동의 검사(`OcrConsentGate`) → 설정된 OCR 엔진(`OpenAiVisionOcrEngine` 또는 `ClovaOcrEngine`+규칙 기반 구조화) → fencing 검증과 결과 commit → ACK → Job polling·결과 조회
- 검수: OCR 원문·정규화 참고값과 사용자 확정값을 구분하며 확정 처방에는 사용자 확정값만 사용
- 실패 처리: 접수 오류는 API 오류로 반환하고, 접수 후 Provider timeout·장애·처리 실패는 Worker의 재시도·최종 실패 정책을 적용해 Job 상태 조회로 전달

사용자 수정은 OCR이 성공해 생성된 추출 필드에만 적용할 수 있습니다. 전체 OCR 실패 후 처방 필드를 새로 입력하는 수동 입력 경로는 현재 구현되어 있지 않으며, 실패한 문서는 OCR을 다시 실행해야 합니다.

현재 API의 `202 Accepted`는 비동기 Job 접수 응답입니다. 접수 API는 Provider를 직접 호출하지 않습니다. Worker에는 `OCR_STRUCTURE_LLM_ENABLED` 기반 구조화기와 동의 gate를 조립하는 경로가 있고 기본값은 `false`입니다. 다만 현재 공용 `LlmPrescriptionStructurer`는 승인된 최소전송 selector가 마련되기 전 Provider 호출을 차단하고 규칙 기반 결과와 `llm_processing=SKIPPED_MINIMIZATION`을 반환합니다. 조립·동의 검사 구현과 실제 LLM 전송·v4 provenance·실패 복구 완료를 구분합니다. 근거는 `apps/ai_worker/core/runtime_assembly.py`, `apps/ai_worker/tasks/ocr/consent.py`, `packages/ocr_runtime/llm/structurer.py`입니다.

### 복약 가이드 LLM — MVP 구현

- 진입점: `POST /api/v1/guides`
- 구현: `apps/backend/app/services/guide_ai/`, `apps/backend/app/services/guides.py`
- 입력: 사용자에게 속한 확정 처방의 약물 정보
- 처리: FastAPI가 OpenAI를 직접 호출하고 같은 요청 안에서 GUIDE 상태와 결과를 저장
- 출력 제한: 약명·용량·횟수·복용 시점·기간은 확정 처방에서 결정론적으로 렌더링하고, AI는 처방 변경이나 새로운 의료 주장을 만들지 않음

### 복약 챗봇 LLM — MVP 구현

- 진입점: `POST /api/v1/chat-sessions/{session_id}/messages`
- 구현: `apps/backend/app/services/chat_ai/`, `apps/backend/app/services/chat.py`
- 입력: 현재 사용자 질문, 세션에 연결된 확정 약물 목록과 `history` 배열
- 처리: USER 메시지 저장 → OpenAI 단일 응답 생성 → ASSISTANT 메시지 저장을 같은 요청에서 완료
- 문맥 제한: `CHAT_HISTORY_CONTEXT_ENABLED=false`이면 history를 조회하지 않고 빈 배열을 전달한다. 기본값은 `false`이며, Local에서는 `true`와 `false`를 허용하고 Staging에서는 `true`를 Config validation에서 거부한다. Issue #838 Accepted Decision과 `EXT-PRIV-003` 승인에 따라 Production은 명시적 opt-in으로만 `true`를 허용한다. 활성화 시에도 같은 세션의 현재 질문 이전 완료 대화만 최대 3쌍 전달하고(교차 세션 배제), 사용자·세션 식별자, 처방전 이미지와 OCR 원문·미검수 값은 전달하지 않는다.
- 안전 제한: 현재 runtime의 단일 `chat-prompt-v6`는 과거 USER 진술과 ASSISTANT 답변을 검증된 현재 사실로 취급하지 않고 현재 확정 medications를 우선한다. 추측·임의 복용 변경·확인하지 않은 인용 생성을 금지하고, 안전상 중요한 과거 정보는 현재도 해당하는지 확인하며 명시된 현재 응급·고위험 상황에서는 도움 안내를 우선한다. 생략된 약물 대상을 하나로 특정할 수 없으면 medications의 복수 약물을 나열하지 않고 약명·제품명·성분을 재확인한다. 가장 최근의 명시적 USER 정정과 직전 ASSISTANT의 미해결 확인 질문을 이어받고, 이미 입력에 있는 정보는 다시 묻지 않는다. `chat-prompt-v5`는 historical snapshot이며 현재 runtime에서 선택되지 않는다.

이 안전 제한은 현재 프롬프트와 단위·계약 테스트의 범위입니다. [Issue #129](https://github.com/AI-HealthCare-05/AH_05_04/issues/129)은 `chat-v2-history-eval-v1` 결정론적 replay, 최대 입력의 Local application-path latency와 PII sentinel 비복제를 검증했습니다. [Issue #306](https://github.com/AI-HealthCare-05/AH_05_04/issues/306)은 동결된 `chat-v3-history-eval-v1`에 대상 불명확·현재 응급 우선 사례와 30회 live 분류 집계를 추가했습니다. [2026-09-09 live 실행](archive/validation/issue-306-chat-live-evaluation.md)은 당시 v3 기준 대상 불명확 재확인 30/30, 세 응급 case의 baseline/history 6/6과 PII 비복제를 통과했습니다. Issue #581의 `chat-v4-conversation-quality-eval-v1`은 v3 16 case와 원 재현 흐름·별도 과량 복용을 포함한 신규 11 case, 총 27 case의 현재 canonical 합성 평가셋입니다. 새 사례는 8개 품질 축별 expectation을 독립 채점하며, 이미 발생한 중복 복용과 과량 복용의 baseline/history 4개 경로를 live blocking gate에 포함합니다. 결정론적 replay는 실제 Provider 품질이나 Production 승인 근거가 아닙니다.

### 제한된 CLOSED_DEMO RAG 조립 및 로컬 Chat RAG 실측 경로

Backend lifespan과 DI에는 Guide·Chat의 별도 검색·생성 경로를 조건부로 조립하는 코드가 있습니다. 두 flag는 기본 비활성입니다. Chat은 Local 환경과 공개 flag 차단 조건을 따르고, Guide는 허용 대상·최대 7일 기간·공개 flag 및 일반 Guide Runtime 차단 조건을 검사합니다. [기술 스택](technology-stack.md)의 소스 연결과 [Guide 경계 결정](archive/decisions/2026-09-21-guide-closed-demo-rag-provider-boundary.md)의 승인 대기 상태를 함께 확인합니다. 이 경로를 일반 사용자용 정규 RAG·Citation·의료 안전 공개 승인으로 간주하지 않습니다.

또한 PR #17~#21에서 로컬 비공개 식약처 평가 코퍼스(`114`개 활성 문서 · `2,497`개 청크) 기반 Chat RAG 실측 경로를 구현해 검증했습니다. `AppDbChatEvidenceRetriever`가 `[제품명 | 섹션명]` 문맥 청킹과 약물명 가드로 `pgvector + BM25` RRF 후보 `15`개를 추리고, `OpenAILlmReranker`(`gpt-4o-mini`, `CHAT_CITATION_RAG_RERANK_ENABLED`)로 재정렬한 뒤 `gpt-4o` `strict json_schema` 출력과 `rule_plus_nli` 검증기를 거쳐 인용 응답을 생성합니다(Hold-out `Recall@5 = 0.9375`, `Top-1 = 0.8333`, `E2E 10/10`, `Critical 오인용 0건`). 상세 기록은 [ADR 0004](adr/0004-chat-rag-measured-slice-selection.md)과 [검색 실패 분석](failures/20261202-chat-rag-retrieval-failure-analysis.md)을 참고합니다.

## 구현 상태 표

| 영역 | 상태 | 현재 연결 여부 | 전환 조건 |
| --- | --- | --- | --- |
| 비동기 OCR | MVP 구현 | FastAPI 접수 → Outbox → Redis Stream → Worker `ClovaOcrEngine`(코드 기본 폴백) 또는 `OpenAiVisionOcrEngine`(`envs/example.local.env` 활성화, `gpt-4o`, PNG/JPEG, `OcrConsentGate` 필수) → 결과 조회 | 현재 Job·오류 처리·검수 흐름 유지 |
| Backend 동기 가이드 | MVP 구현 | FastAPI → OpenAI | 내부 staging 검증. Production은 근거·검증 원칙 또는 코드로 강제되는 제한 모드와 재현 가능한 안전 기준 구현 후 전환 |
| Backend 동기 챗봇 | MVP 구현 | FastAPI → OpenAI. history는 기본 빈 배열이며 Local 또는 승인된 Production explicit opt-in에서만 최대 3쌍 | 실제 Production 활성화 전 질문 admission·동시성·DB 수용량과 근거·검증 안전 조건 충족 필요 |
| AI Worker | OCR 실행 구현 | Consumer·OCR Provider(`clova` 폴백 / `openai_vision` 동의 필수)·Outbox Publisher·복구 Scheduler 연결 | Production health check·운영 관제·배포 조립·실제 환경 smoke 완료 필요 |
| Track E 비-RAG LLM 확장 | Approved v4 target — Partially implemented | Worker 조립·동의 gate와 규칙 구조화 경로가 있다. 현재 최소전송 selector 미연결로 LLM 전송은 `SKIPPED_MINIMIZATION`; Provider 장애를 숨기는 fallback 완료 주장이 아님 | 최소 allowlist, versioned schema·prompt·validator, raw/rule/draft/corrected/confirmed provenance와 실패 복구 구현 |
| MFDS 공식 Identity | Approved v4 target — Not implemented | 연결되지 않음 | Source Snapshot·Catalog, Candidate Resolver, Single Candidate Gate, 사용자 확인·거절, append-only Identification과 Preflight 구현 |
| Rule-first RAG·Citation 전체 통합 | Approved v4 target — 전체 완료 아님 | 검색·검증 구성요소, 제한된 `CLOSED_DEMO` 경로, 로컬 Chat RAG 실측 경로(`PR #17~#21`, Hold-out `Recall@5 = 0.9375`)는 구현. 일반 공개 경로·Release 완료와 구분 | 고정 LangGraph, 승인 Rule/Evidence, 결정적 Citation 완전성 검증과 fail-closed fallback 구현 |
| AI 응답 평가 | RAG-00 Approved Target — Not implemented | 자동 배포 게이트가 아니며 미실행은 `execution_status=NOT_EVALUATED`, `decision_status=null` | `HOLDOUT`·`SAFETY_REGRESSION`·`END_TO_END_RAG` 실행, versioned 지표·분모·신뢰구간과 승인 증빙 구현. 실행 완료 후 분모·표본·독립 Group 부족일 때만 `INCONCLUSIVE` |
| OTC 상호작용 | Track F Approved v4 target — Not implemented | 연결되지 않음 | 기존 Chat의 `OTC_INTERACTION` 유형에서 처방약–OTC Rule을 먼저 실행하고 Evidence·Citation·Safety fallback 적용 |

## Post-MVP-1 전체 비동기 흐름 — Approved target / 전체 통합 미완료

OCR의 Job·Outbox·Redis·Worker 경로는 현재 구현입니다. 아래 전체 목표는 Guide·Chat 비동기 확장과 OCR LLM·RAG·Safety 통합까지 포함하며, 현재 OCR 처리나 Local 검증만으로 완료되지 않습니다.

목표 흐름은 `API → AI_JOB·OUTBOX_EVENT 동일 transaction commit → Outbox publisher → Redis Stream → Worker claim/lease/fencing → Provider·RAG·검증 → 결과 commit → ACK → REST polling`이다. OCR·Guide·Chat은 공통 6개 Job 상태를 쓰고, 처방 version 변경 결과는 `STALE`로 차단한다. OCR Job 안의 비-RAG LLM 구조화는 Retrieval이나 외부 의료 Source를 호출하지 않는다. 자동 Guide는 모든 활성 처방약의 현재 Identification이 Runtime Bundle과 호환될 때만 Job을 접수한다. Chat은 Identification 완료 전에도 최소 Safety Intake Job을 접수할 수 있지만 `ROUTINE` 분기만 Identification Preflight 통과 후 일반 Rule·Retrieval·Composer를 실행한다. 근거 부족·검증 실패는 생성 답변을 폐기하고 승인 fallback 또는 공개 차단으로 처리한다.

Redis Consumer·retry/reclaim, Outbox reconciler와 commit-before-ACK는 OCR 경로에 구현되었다. 후속 확장에서는 대상별 멱등성·소유권·STALE 계약과 장애 테스트를 함께 검증해야 한다. `ASYNC_OCR → ASYNC_GUIDE → ASYNC_CHAT` 신규 접수 canary 전환과 rollback 뒤 기존 Job drain은 목표 전환 정책이며 현재 배포 flag의 구현을 뜻하지 않는다. 공개 기능은 [외부 승인 게이트](./release-gates/post-mvp-1-external-approvals.md)를 별도로 충족한다.

`SECURITY.md`의 근거·모델·프롬프트·검증 결과 추적은 장기 안전 원칙으로 유지합니다. 일반 공개용 RAG·Citation·Safety 전체 통합의 미완료 표시는 이 원칙을 폐기하거나 충족한 것으로 간주한다는 의미가 아닙니다. 의미 기반 NLI는 Post-MVP-1 완료 게이트에서 제외되며 결정적 Citation 완전성과 Source·Safety 검증을 먼저 적용합니다.
