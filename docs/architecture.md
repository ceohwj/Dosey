# 시스템 아키텍처

## 목적과 범위

현재 MVP의 실제 실행 구조와 Approved Contract Freeze v4의 Post-MVP 목표 구조를 구분해 기록합니다. 현재 OCR은 FastAPI 접수 → Outbox → Redis Stream → AI Worker의 비동기 경로로 처리하고, 가이드·챗봇의 기본 생성은 FastAPI 요청 안에서 외부 AI 호출까지 완료합니다. 비-RAG OCR LLM의 Worker 조립·동의 gate는 구현됐지만 기본 flag는 꺼져 있고, 공용 구조화기는 승인된 최소전송 selector가 연결되기 전 LLM 호출을 건너뛰어 규칙 결과와 `SKIPPED_MINIMIZATION`을 반환합니다. v4 provenance·실제 전송 및 전체 MFDS Identity·RAG·Citation·Safety 통합 완료는 별도 판단입니다. Worker 구현과 Production 배포 조립 상태는 [배포 문서](./deployment.md), 기술·버전 목록은 [기술 스택](./technology-stack.md)에서 구분합니다.

## 현재 MVP 구성요소

| 구성요소 | 현재 책임 |
| --- | --- |
| Frontend | 회원가입·로그인, 처방전 업로드·OCR 조회, OCR 필드 검수·수정, 처방 확정, Guide 생성·조회, Chat 세션·이력·메시지를 실제 API에 연결하고 각 실제 화면에 표시 |
| Nginx | FastAPI 요청을 전달하는 리버스 프록시 |
| FastAPI Backend | 인증·인가, 파일·처방·대화 상태 관리, OCR Job 접수·조회·검수, 동기 가이드·챗봇 orchestration |
| `apps/backend/app/services/ocr.py` | 문서 소유권 확인과 OCR Job·Outbox 접수, 결과 조회·검수. 접수 API는 Provider를 직접 호출하지 않음 |
| `apps/backend/app/services/guide_ai/` | 확정 처방만 입력받아 OpenAI 복약 가이드 생성 |
| `apps/backend/app/services/chat_ai/` | 현재 질문, history 배열(기본 빈 배열)과 확정 약물 목록을 입력받아 OpenAI 단일 응답 생성 |
| PostgreSQL | 사용자, 의료문서, OCR 결과, 확정 처방, 가이드, 채팅 상태 저장 |
| 로컬 파일시스템 | `STORAGE_DIR` 아래 처방전 원본 저장. Backend 이미지 기본값 `/app/uploads/medical_documents`는 로컬 Compose의 `medical_uploads:/app/uploads` 아래에 위치하며 환경별 override와 실제 영속성은 배포 시 확인 |
| Redis | OCR 작업을 Redis Stream으로 전달하고 Consumer Group으로 소비 |
| AI Worker | Outbox Publisher·Consumer·복구 Scheduler 실행, CLOVA OCR·규칙 구조화, lease·fencing 검증 후 결과 commit·ACK |

Backend는 SQLAlchemy asyncio와 `asyncpg`를 사용합니다. OpenAI 클라이언트는 FastAPI lifespan에서 프로세스 단위로 생성하고 가이드·챗봇이 공유합니다.

## 현재 데이터 흐름

1. 로컬 Frontend는 기본적으로 `http://localhost:8000`의 FastAPI를 직접 호출합니다. 배포 환경에서는 Nginx의 `/api/` proxy를 통해 FastAPI에 전달합니다.
2. FastAPI가 사용자 권한을 확인하고 처방전 파일과 메타데이터를 저장합니다.
3. OCR 접수 API는 Job·Outbox를 transaction으로 저장하고 `202 Accepted`를 반환합니다. Worker runtime의 Publisher가 Redis Stream에 발행하면 Consumer가 CLOVA OCR·규칙 기반 구조화를 실행하고 fencing 검증 후 결과와 완료 상태를 commit한 뒤 ACK합니다. Frontend는 Job 상태를 polling하고 완료 후 OCR 결과를 조회합니다.
4. 사용자가 OCR 필드를 검수·수정한 뒤 확정 처방을 생성합니다.
5. Frontend는 처방 확정 응답의 `prescription_id`로 가이드 생성 API를 호출합니다. Backend는 확정 처방을 읽고 OpenAI를 직접 호출한 뒤 생성 결과를 저장하고 `201 Created`로 응답하며, Frontend는 응답의 `guide_id` 화면으로 이동합니다.
6. 챗봇 메시지 API는 USER 메시지를 저장하고 OpenAI 단일 응답을 생성한 뒤 ASSISTANT 메시지를 저장하고 `201 Created`로 응답합니다. 같은 세션의 요청은 DB row lock으로 직렬화합니다.
7. OCR 실행 실패는 Worker의 재시도·최종 실패 정책과 Job 상태 조회로 전달됩니다. 동기 가이드·챗봇의 timeout·제공자 장애·응답 처리 실패는 정해진 API 오류로 반환합니다.

현재 AI 입력에는 기능 수행에 필요한 최소 데이터만 전달합니다. 처방전 이미지, OCR 원문·미검수 값과 사용자·세션 식별자는 가이드·챗봇 AI 경계를 넘지 않습니다. 챗봇의 이전 대화는 기본적으로 조회하지 않고 `history: []`를 전달합니다. Local 또는 Issue #838 Accepted Decision과 `EXT-PRIV-003` 승인 범위에서 명시적으로 opt-in한 Production에서 `CHAT_HISTORY_CONTEXT_ENABLED=true`일 때만 현재 질문 이전의 동일 세션 완료 대화를 최대 3쌍 전달하며, Staging 활성화와 교차 세션 대화는 엄격히 배제합니다.

## 구현 수준 구분

- **Backend·Worker MVP 구현**: 인증, 업로드, 비동기 OCR 접수·처리·조회, OCR 필드 수정, 처방 확정, 동기 가이드와 챗봇 API
- **Frontend API 연결**: 인증, 처방전 업로드, OCR 실행·조회, OCR 필드 검수·수정, 처방 확정, Guide 생성·조회, Chat 세션·이력·메시지
- **PostgreSQL 실제 E2E 완료 범위**: 회원가입 → 로그인 → 업로드 → OCR → 검수·수정 → 처방 확정
- **전체 AI E2E 확인 필요**: Guide 생성 → Guide 조회 → Chat 진입과 실제 OpenAI 응답까지의 전체 흐름은 최종 완료로 표시하지 않음
- **RAG 구현 구성요소·로컬 실측 및 제한 경로**: Source·검색·평가 구성요소와 조건부 `CLOSED_DEMO` Guide/Chat 조립 경로가 있다. 또한 PR #17~#21로 로컬 전용 Chat RAG 실측 경로(`AppDbChatEvidenceRetriever`, `[제품명 | 섹션명]` 문맥 청킹·약물명 가드, `OpenAILlmReranker`, `strict json_schema`, `rule_plus_nli` 검증기)를 구현·검증했다. 각 flag(`PUBLIC_TRACK_F_ENABLED` 등)의 기본값은 비활성이고 환경·대상·기간·승인 조건을 따르며, 일반 사용자용 공개 RAG·Release Gate 완료를 뜻하지 않는다. 상세 실측 결과는 [ADR 0004](adr/0004-chat-rag-measured-slice-selection.md)와 [검색 실패 분석](failures/20261202-chat-rag-retrieval-failure-analysis.md)에서 확인한다.
- **Post-MVP 전체 실행 흐름의 잔여 범위**: OCR LLM의 최소전송·provenance·Worker 확장, MFDS Source/Catalog·Candidate Resolver·Identification·Preflight, Rule-first RAG·Citation·Safety와 AI 평가의 통합 및 Guide·Chat 비동기 확장. 개별 구성요소 구현 여부는 각 계약·구현 증빙에서 확인

CLOSED_DEMO 경로는 기본 생성과 별도 조립이다. 현재 코드의 존재를 [Guide 경계 결정](archive/decisions/2026-09-21-guide-closed-demo-rag-provider-boundary.md)의 승인 대기 해소나 [공개 게이트](release-gates/post-mvp-1-external-approvals.md) 통과로 해석하지 않는다.

## Post-MVP-1 목표 구조 — Approved v4·RAG-00 target / Not implemented

아래는 전체 목표 구조입니다. OCR의 Job·Outbox·Redis·Worker 경로는 이미 구현되었으며, 이것만으로 Guide·Chat 비동기 확장과 전체 목표 계약의 구현을 완료했다고 보지 않습니다.

- OCR·Guide·Chat을 공통 `AI_JOB`의 `PENDING`, `PROCESSING`, `RETRY_WAIT`, `COMPLETED`, `FAILED`, `STALE` 상태로 처리한다.
- API는 PostgreSQL transaction에서 Job과 Transactional Outbox를 함께 commit하고, publisher가 Redis Stream에 at-least-once로 전달한다. Worker는 lease·fencing token을 사용하며 결과 DB commit 뒤에만 ACK한다.
- 결과는 불변 `prescription_version_id`에 귀속하고 active version이 아니면 `STALE`로 공개를 차단한다.
- Track B는 사용자가 확인한 schedule에서 occurrence를 생성하고 Check-in·감사 이력을 관리한다. Track C는 `NOT_TAKEN` 뒤 Safety assessment → Barrier → Support → ActionPlan 순서를 따른다.
- Track E는 Current의 feature flag 기반 LLM 구조화를 OCR Job으로 이관하고, CLOVA 결과의 승인된 최소 필드만 전송하며 raw/rule/draft/corrected/confirmed provenance를 분리한다. 사용자 원본 대조·수정·확정 뒤에만 불변 Prescription Version을 만든다.
- Track F는 사용자 확정 `medication_name + nullable strength_text`를 MFDS Source/Catalog에서 검색하고, Single Candidate Gate를 통과한 최대 1개 후보를 사용자 확인·거절로 연결한다. 확인은 append-only Identification을 만든다. 자동 Guide는 모든 활성 약이 현재 Runtime Release Bundle에서 `MATCHED`일 때만 Job을 접수한다.
- Chat은 Identification 완료 전에도 최소 Safety Intake Job을 접수할 수 있다. `URGENT | EMERGENCY | UNKNOWN`은 승인 Safety Flow로 종료하고 일반 Retrieval·Composer·Provider를 호출하지 않는다. `ROUTINE`만 Identification Preflight를 통과한 뒤 Full Execution Context를 원자적으로 확장하고 일반 Rule·RAG를 실행한다.
- Track F는 [RAG Runtime Target](./contracts/targets/post-mvp-1/rag-runtime-v1.md)의 고정 LangGraph Node·조건부 Edge와 Application Service Guard 경계를 따른다. 자유 ReAct, 열린 웹 검색과 설명용 단축어를 별도 Node ID로 구현하지 않는다.
- OTC는 별도 Track D, 화면 또는 전용 API가 아니다. 기존 Chat의 `OTC_INTERACTION` 질문 유형에서 승인된 처방약–OTC `interaction_rule`과 `rule_evidence`를 먼저 실행하고 Citation·Safety 경로를 공유한다.
- 의미 기반 NLI와 고급 reranking은 Post-MVP-1 완료·공개 게이트에서 제외한다. Post-MVP-1은 결정적 Citation 완전성과 정책 검증을 적용한다.
- `ASYNC_OCR`, `ASYNC_GUIDE`, `ASYNC_CHAT`으로 신규 접수 경로를 단계 전환한다. `PUBLIC_TRACK_C`, `PUBLIC_TRACK_F`는 별도 외부 승인 게이트 전까지 닫으며 OTC는 F 게이트를 공유한다.

현재 OCR 비동기 경로와 Guide·Chat 동기 one-cycle을 기준으로 후속 확장 범위를 구분합니다. 목표를 구현하는 PR은 관련 계약, migration, OpenAPI/DTO, 계약·통합 테스트와 운영 증빙을 함께 갱신해야 한다.

## 주요 결정

- MVP는 가이드와 챗봇의 기존 동기 one-cycle API 계약을 유지합니다.
- Approved v4 목표나 PostgreSQL 전환 완료만으로 OCR LLM·공식 Identity·RAG·Citation·Safety·OTC·AI 평가를 구현된 기능이나 통과한 배포 게이트로 표시하지 않습니다.
- Redis와 AI Worker의 존재만으로 비동기 처리가 구현됐다고 간주하지 않습니다.
- RAG·Citation 테이블의 존재만으로 검색·인용 기능이 구현됐다고 간주하지 않습니다.
- 운영 모델·timeout·동시 생성량·DB pool 수용량·외부 전송 데이터 승인은 `docs/deployment.md`에 실제 배포값으로 기록합니다.
