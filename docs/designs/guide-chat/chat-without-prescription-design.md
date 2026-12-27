# 비처방전 로그인 사용자 복약 챗봇 설계 (`CONTRACT_REQUEST`)

- **상태**: Implemented (`CONTRACT_REQUEST` APPROVED 2026-12-27, 검증 및 `dosey_reviewer` 최종 독립 검토 진행)
- **작성일**: 2026-12-27
- **작업 브랜치 / 방식**: `feat/chat-without-prescription` · **2번 방식**(설계 승인 후 구현 → 완료 시 `dosey_reviewer` 최종 독립 검토)
- **관련 문서 / 계약**:
  - [복약 챗봇 Backend–AI Core 계약](../../contracts/current/medication-chat-ai-backend.md)
  - [복약 Chat Claim·Citation 응답 및 영속화 계약 v1](../../contracts/current/chat-claim-citation-v1.md)
  - [API 문서](../../api.md)
  - [데이터 스키마](../../data-schema.md)
  - [에이전트 운영 절차](../../ai/workflow.md)

---

## 1. 문제 정의 및 배경

**현재 복약 챗봇은 확정 처방전이 없으면 세션을 만들 수 없고 답변도 생성할 수 없다.** 이 제약 때문에 처방전을 아직 등록하지 않은 로그인 사용자가 일반 의약품·복약 질문을 할 수 없고, 로컬 AI 시연 경로도 처방전 등록 단계에서 끊긴다.

- **현재 동작 (Baseline)**:
  - DB/ORM (`apps/backend/app/models/chat.py`): `ChatSession.prescription_id`와 `ChatSession.prescription_version_id`가 모두 `nullable=False`다.
  - HTTP API (`apps/backend/app/apis/v1/prescription_routers.py`): 세션 생성·조회가 `/api/v1/prescriptions/{prescription_id}/chat-sessions`와 `/api/v1/prescriptions/{prescription_id}/chat-session`에만 묶여 있다.
  - AI Core 입력 스키마 (`apps/backend/app/services/chat_ai/schemas.py`): `ChatGenerationInput.medications`가 `min_length=1`로 빈 목록을 거부한다.
  - Frontend (`apps/frontend/src/pages/ChatPage.tsx`): `getLatestPrescription()`이 `404 PRESCRIPTION_NOT_FOUND`를 반환하면 처방전 등록 안내 차단 화면으로 이동해 대화를 막는다.

---

## 2. 포함 / 제외 범위

- **포함**:
  - 로그인한 사용자(`SELF` 프로필)가 처방전 없이 일반 복약 챗봇 세션을 생성·조회하고 메시지를 주고받는 흐름.
  - `chat_session`의 `prescription_id`·`prescription_version_id`를 `NULL` 허용으로 확장하는 단일 forward migration과 쌍(pair) 일관성 `CHECK` 제약.
  - `medications=[]` 입력 경계 및 처방전 부재 전용 프롬프트 안전 규칙.
  - Frontend 일반 상담 UI(배지·질문 프리셋·비차단 처방전 등록 유도 버튼).
- **제외 (Non-goals)**:
  - 비로그인 게스트 사용자 챗봇 허용.
  - 비동기 `ai_job` 테이블의 `CHAT` Job `prescription_version_id NOT NULL` 제약 변경.
  - 일반 세션을 추후 처방전 등록 시 처방전 세션으로 자동 승격·병합하는 기능.
  - `PUBLIC_TRACK_F_ENABLED` 등 외부 공개 게이트 해제.
  - 외부 DUR(의약품안전사용서비스) 데이터베이스 신규 연동.

---

## 3. 목표 설계 및 `CONTRACT_REQUEST`

### 3.1 전체 요청 흐름

```mermaid
flowchart TD
    A["사용자 /chat 진입"] --> B{"URL에 prescription_id<br/>쿼리 존재?"}
    B -- "예 (유효 UUID)" --> C["기존 처방전 세션 흐름<br/>GET/POST /prescriptions/{id}/chat-session(s)"]
    B -- "예 (형식 오류)" --> X["오류/안내 화면 유지<br/>(일반 모드 무음 폴백 금지)"]
    B -- "아니오" --> D["GET /api/v1/prescriptions/latest"]
    D -- "200 OK" --> C
    D -- "404 PRESCRIPTION_NOT_FOUND" --> E["일반 모드 진입<br/>GET /api/v1/chat-sessions/latest"]
    E -- "404 CHAT_SESSION_NOT_FOUND" --> F["POST /api/v1/chat-sessions<br/>(prescription_id=null 생성)"]
    E -- "200 OK" --> G["메시지 목록 조회<br/>GET /api/v1/chat-sessions/{id}/messages"]
    F --> G
    G --> H["POST /api/v1/chat-sessions/{id}/messages"]
    H --> I["ConsentPurpose.CHAT 동의 확인<br/>→ 세션 행 잠금(FOR UPDATE)"]
    I --> J{"prescription_id 존재?"}
    J -- "예" --> K["active_version 검증 + 확정 약물 조회"]
    J -- "아니오" --> L["버전 검증 생략 + medications=[]"]
    K --> M["사전 응급 가드 → 검색/생성/인용 검증"]
    L --> M
    M --> N["메시지 저장 및 201 응답<br/>(Cache-Control: no-store)"]
```

### 3.2 기존 구조 재사용 검토

- 기존 `chat_session`, `chat_message`, `chat_citation`, `chat_message_feedback` 테이블과 `idx_chat_session_profile_activity` 인덱스를 그대로 재사용한다.
- `get_or_create_self_profile_id()`와 `owned_by_self()`(`apps/backend/app/repositories/profile_ownership.py`)를 재사용해 처방전이 없는 신규 사용자의 `SELF` 프로필 생성과 소유권 격리를 유지한다.
- 별도 `session_type` 컬럼이나 새 테이블은 추가하지 않는다. `prescription_id IS NULL` 여부만으로 일반 세션과 처방전 세션을 명확히 구분한다.

### 3.3 DB 스키마 및 Forward Migration Delta

- **대상 모델**: `apps/backend/app/models/chat.py` (`ChatSession`)
- **신규 migration**: 현재 Alembic head(`927a1b2c3d4e`) 기반 단일 forward migration(승인 후 `apps/backend/alembic/versions/` 아래 작성).
- **컬럼 변경**:
  - `prescription_id`: `nullable=False` → `nullable=True`
  - `prescription_version_id`: `nullable=False` → `nullable=True`
  - `ChatSession.prescription` ORM 관계 타입: `Mapped["Prescription | None"]`으로 정렬.
- **제약 조건 변경**:
  - 기존 복합 외래키 2개(`fk_chat_session_prescription_profile`, `fk_chat_session_prescription_version_prescription`)는 PostgreSQL 기본 `MATCH SIMPLE` 동작으로 두 컬럼이 `NULL`일 때 통과하므로 그대로 유지한다.
  - 반쪽 `NULL`(둘 중 하나만 `NULL`) 상태를 막기 위해 일반 `CheckConstraint` 1개를 추가한다.
    ```sql
    CHECK (
      (prescription_id IS NULL AND prescription_version_id IS NULL)
      OR (prescription_id IS NOT NULL AND prescription_version_id IS NOT NULL)
    )
    ```
    제약 이름: `chk_chat_session_prescription_pair`
- **금지 사항 준수**: DB Trigger, RLS(행 수준 보안), Stored Procedure, 사용자 정의 DB 함수(UDF)는 추가하지 않는다(`scripts/ci/check_database_logic.py` 검증 필수).
- **기존 데이터 영향**: 기존 `chat_session` 행은 두 컬럼 모두 `NOT NULL`이므로 새 제약을 즉시 만족한다.

### 3.4 공유 HTTP API 및 DTO Delta

| 구분 | 메서드·경로 | 변경 내용 | 비고 |
| --- | --- | --- | --- |
| 기존 유지 | `POST /api/v1/prescriptions/{prescription_id}/chat-sessions` | 변경 없음 | 처방전 세션 생성 하위 호환 100% 유지 |
| 기존 유지 | `GET /api/v1/prescriptions/{prescription_id}/chat-session` | 변경 없음 | 처방전 세션 재조회 하위 호환 100% 유지 |
| **신규** | `POST /api/v1/chat-sessions` | `201 Created`, `ChatSessionResponse` | 로그인 사용자 `SELF` 프로필 기준 `prescription_id=null`, `prescription_version_id=null` 활성 세션 생성 |
| **신규** | `GET /api/v1/chat-sessions/latest` | `200 OK` / `404 CHAT_SESSION_NOT_FOUND` | `SELF` 소유 `prescription_id IS NULL AND session_status = 'ACTIVE'` 최신 1건 조회. 없으면 생성하지 않음 |

- **DTO 변경 (`apps/backend/app/dtos/chat.py`, `apps/frontend/src/api/chat.ts`)**:
  - `ChatSessionData.prescription_id`: `UUID` → `UUID | None` (필수·nullable, 기본값 없음)
  - `ChatSessionData.prescription_version_id`: `UUID` → `UUID | None` (필수·nullable, 기본값 없음)
  - Frontend `ChatSessionResponse.data.prescription_id`, `prescription_version_id`: `string` → `string | null`
- **경로 배치**: 신규 두 엔드포인트는 `apps/backend/app/apis/v1/chat_routers.py`(prefix `/chat-sessions`)에 등록한다. FastAPI 정적 경로(`/latest`)와 동적 경로(`/{session_id}/messages`)는 세그먼트 수가 달라 충돌하지 않는다.
- **기존 세션 메시지 경로**: `GET/POST /api/v1/chat-sessions/{session_id}/messages`는 경로·요청·응답 구조를 그대로 유지한다.

### 3.5 Backend–AI Core 계약 및 `medications=[]` 경계

- `ChatReplyInput.prescription_id` (`apps/backend/app/services/chat_ai/__init__.py`): `UUID` → `UUID | None`.
- `ChatGenerationInput.medications` (`apps/backend/app/services/chat_ai/schemas.py`): `Field(min_length=1, max_length=30)` → `Field(default_factory=list, max_length=30)`.
- `ChatService` (`apps/backend/app/services/chat.py`):
  - `prescription_id is None`인 일반 세션에서는 `_ensure_current_version()`, `_reject_stale_generation()`, `get_version_medications()`를 건너뛰고 `medications=[]`를 AI 엔진에 전달한다.
  - **`ConsentPurpose.CHAT` 동의 확인, `SELECT ... FOR UPDATE` 세션 직렬화, `history` 컨텍스트 규칙, 실패 메시지 쌍 저장(`commit_failed_message_pair`), `Cache-Control: no-store`는 처방전 세션과 동일하게 적용한다.**
- `JobStatusService._chat_result_url()` (`apps/backend/app/services/job_status.py`): `chat_message.session.prescription is None`인 경우 `None`을 반환하거나 `_job_not_found_error()`로 안전 처리하는 방어 분기를 추가한다.
- 프롬프트(`apps/backend/app/services/chat_ai/prompt.py`): `medications=[]` 전용 문맥·안전 규칙을 추가한다.
  - 등록된 처방약이 없으므로 처방 사실(복용 중인 약·용량·시간대)을 추정하거나 지어내지 않는다.
  - "내 약 언제 먹어요?", "아침약 깜빡했어요"처럼 등록 처방에 의존하는 질문에는 등록된 처방 정보가 없음을 알리고 약명·성분명 입력 또는 처방전 등록을 안내한다.
  - 비교 대상이 누락된 병용 질문에는 어느 약·성분과 비교하는지 확인을 요청하고, 근거 없이 병용 안전성을 단정하지 않는다.
  - 일반적인 의약품·복약 지식 질문은 허용하고, 복약과 무관한 일상 대화 고정 거절 문구는 유지한다.
- **Human Owner 확인 필요 (`prompt_version` 정책)**:
  - 대안 A: 기존 `PROMPT_VERSION = "chat-prompt-v6"` 유지(기존 계약·스냅샷 테스트 수정 최소화, 단 동일 버전 문자열에 규칙이 추가됨).
  - 대안 B: `"chat-prompt-v6.1"` 또는 `"chat-prompt-v6-general"`로 버전 분리(평가·감사 추적 명확, 단 `prompt_version` 고정 단언 테스트 갱신 필요).

### 3.6 영향받는 소비자

| 계층 | 파일 | 변경 요약 |
| --- | --- | --- |
| Backend 모델·DB | `apps/backend/app/models/chat.py`, 신규 Alembic migration | `prescription_id`·`prescription_version_id` nullable + `CHECK` 제약 |
| Backend API·DTO | `apps/backend/app/dtos/chat.py`, `apps/backend/app/apis/v1/chat_routers.py` | 신규 2개 엔드포인트, `ChatSessionData` nullable 정렬 |
| Backend 저장소·서비스 | `apps/backend/app/repositories/chat_repository.py`, `apps/backend/app/services/chat.py`, `apps/backend/app/services/job_status.py` | 일반 세션 생성/조회, 버전 검증 분기, `None` 방어 |
| AI Core 경계 | `apps/backend/app/services/chat_ai/__init__.py`, `schemas.py`, `prompt.py` | `prescription_id` nullable, `medications=[]` 허용, 안전 규칙 추가 |
| Frontend | `apps/frontend/src/api/chat.ts`, `pages/ChatPage.tsx`, `pages/ChatPage.css`, `dev-preview/previewFixtures.ts` | 일반 모드 진입, API 함수 2종, 상태 배지·프리셋·비차단 등록 CTA |
| 정본 문서 | `docs/contracts/current/medication-chat-ai-backend.md`, `docs/api.md`, `docs/data-schema.md` | 승인·구현 완료 시 현행 계약·API·스키마 동기화 |
| 테스트 | Backend unit/contract/API/concurrency/migration, Frontend `ChatApi`/`ChatPage` 테스트 | 신규 경로·안전 경계·하위 호환 회귀 검증 |

### 3.7 Human Owner Decision (`CONTRACT_REQUEST`)

- [x] `APPROVED` — 위 DB nullable 확장·신규 API 2종·DTO/AI Core 변경 승인 (`prompt_version`: [ ] A. `chat-prompt-v6` 유지 / [x] B. 전용 프롬프트 분리 `chat-prompt-v6-general` 등, 2026-12-27 Human Owner 확정)
- [ ] `REJECTED` — 반려 (사유: )
- [ ] `REUSE_EXISTING_CONTRACT` — 기존 계약 재사용 지시 (대상: )
- [ ] `NEEDS_MORE_EVIDENCE` — 추가 근거 필요 (요청 사항: )

---

## 4. 개인정보 · 의료 안전 조건

- **개인정보·민감정보 경계**:
  - Provider 페이로드에는 기존과 동일하게 `user_id`, `profile_id`, `session_id`, `prescription_id`, 인증 정보를 넣지 않는다.
  - 일반 세션도 `owned_by_self` 조건으로 본인 `SELF` 프로필만 접근할 수 있고, `ConsentPurpose.CHAT` 동의 없이는 메시지를 보낼 수 없다.
  - 모든 응답에 `Cache-Control: no-store` 헤더를 유지한다.
- **Fail-closed 및 의료 안전 가드**:
  - 사전 응급 가드(`evaluate_chat_emergency_guard`)는 `medications=[]`와 관계없이 LLM 호출 전에 최우선 동작한다.
  - 이미 과량·중복 복용한 상황과 추가·두 배 복용 질문은 기존 고정 안전 응답 규칙을 유지한다.
  - 약의 중단·증량·감량 지시를 금지하고, `medications=[]` 상태에서 개인 처방 환각과 근거 없는 병용 안전성 단정을 금지한다.
  - URL에 잘못된 `prescription_id` 쿼리가 들어왔을 때 일반 모드로 조용히 폴백하지 않는다(타인 처방·오타 ID를 일반 세션으로 오인 방지).

---

## 5. 4관점 사전 검토

새 기능 추가, 공유 계약·DB 변경, AI·의료 안전 변경 설계 시 메인 에이전트가 직접 작성한다. 구현 완료 후 독립 검토(`dosey_reviewer`·교차 도구 검토)와 Human Owner 승인을 대체하지 않는다.

| 관점 | 확인한 위험·빈틈 | 설계 반영·완화 조치 | 남는 제약·결정 필요 |
| --- | --- | --- | --- |
| **의료 AI** | `medications=[]`일 때 모델이 처방약·복용 시점을 환각하거나 병용 안전성을 근거 없이 단정할 위험. 기존 프롬프트 예시가 처방 존재를 전제함. | 사전 응급 가드 최우선 유지, 처방 의존 질문에 등록 처방 없음 안내 및 약명·처방전 등록 유도, 비교 대상 누락 병용 질문 시 확인 요청, 일반 의약 지식과 개인 처방 확인을 명확히 분리. | `prompt_version`을 `chat-prompt-v6`로 유지할지 분리할지 Human Owner 결정 필요. 프롬프트 지침은 결정적 검증기가 아니므로 평가셋으로 확인 필요. |
| **아키텍처** | `prescription_id`·`prescription_version_id` 반쪽 `NULL` 저장, 기존 처방전 버전 검증·`job_status` 코드의 `None` 역참조, `ai_job` 계약과의 혼선. | 기존 `chat_session` 재사용, `chk_chat_session_prescription_pair` CHECK 제약으로 반쪽 `NULL` 차단, `prescription_id is None` 시 버전 검증/fencing 명시 분기, `JobStatusService._chat_result_url()` `None` 방어, 비동기 `ai_job`은 이번 범위에서 제외. | 추후 일반 세션을 처방전 세션으로 승격하려면 별도 설계·계약 필요. `alembic` head(`927a1b2c3d4e`) 직렬 유지. |
| **보안/개인정보** | 처방전 없는 신규 사용자의 `SELF` 프로필 누락, 타 사용자 일반 세션 접근, `ConsentPurpose.CHAT` 우회, 잘못된 `prescription_id`의 일반 모드 무음 폴백. | `get_or_create_self_profile_id()`로 프로필 멱등 생성, `owned_by_self` 소유권 격리 유지, `ConsentPurpose.CHAT` 동일 강제, `Cache-Control: no-store` 유지, 잘못된 `prescription_id` 쿼리는 일반 모드로 전환하지 않음. | `PUBLIC_TRACK_F_ENABLED=false` 유지. 실제 환자 정보·처방전은 사용하지 않고 합성 데이터로만 검증. |
| **평가/UX** | 처방전 유무 상태를 사용자가 혼동하거나 "내 약 언제 먹어?" 질문에 막히는 경험. 일반 모드 회귀·안전 검증 누락 가능성. | Frontend에 "일반 복약 상담 모드(처방전 미등록)" 배지, 일반 상담용 프리셋, 비차단 "처방전 등록하기" 버튼 제공. `medications=[]` 단위·계약·API·안전 회귀 테스트와 프론트엔드 테스트를 함께 추가. | 실 LLM 비용이 드는 대규모 평가셋 실행은 별도 결정. 현재는 합성 단위·계약·모의 응답 회귀로 우선 검증. |

---

## 6. 검증 및 완료 기준

- **필수 검증 항목 (승인 후 구현 시 실행)**:
  - **마이그레이션 & DB 정책**: `alembic upgrade head`, 반쪽 `NULL` 삽입 거부 테스트(`chk_chat_session_prescription_pair`), `python scripts/ci/check_database_logic.py` (Trigger/RLS/Procedure/UDF 0건).
  - **계약·단위 테스트**: `tests/contract/test_chat_ai_backend_contract.py`, `tests/contract/test_database_logic_policy.py`, `tests/contract/test_backend_ai_worker_import_boundary.py`, `apps/backend/app/tests/chat/test_chat_service.py`, `apps/backend/app/tests/chat_ai/`.
  - **API·동시성 테스트**: 신규 `POST /api/v1/chat-sessions`, `GET /api/v1/chat-sessions/latest` 정상/404/타인 소유 격리/동의 미충족/연속 메시지 직렬화 및 기존 처방전 세션 하위 호환 테스트.
  - **Frontend 테스트**: `apps/frontend/tests/ChatApi.test.ts`, `apps/frontend/tests/ChatPage.test.tsx`, typecheck/build (`404 PRESCRIPTION_NOT_FOUND` 시 일반 모드 진입, 잘못된 `prescription_id` 무음 폴백 방지, 비차단 등록 CTA).
  - **정적 검사**: `uv run ruff check .`, `uv run ruff format . --check`, `uv run mypy apps/backend/app apps/ai_worker`, `python3 scripts/ci/check_agent_hygiene.py`.
- **완료 기준 (2번 방식)**:
  - 위 구현·테스트·정본 문서(`medication-chat-ai-backend.md`, `api.md`, `data-schema.md`) 갱신 완료.
  - 변경을 고정한 뒤 `dosey_reviewer` 최종 독립 검토를 실행하고 `BLOCKING`/`HIGH` 지적을 모두 해소한 상태로 Human Owner에게 PR 검토를 보고한다.
