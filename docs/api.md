# API 명세

## #194 지원 제안·Plan 생성 — 구현 브랜치 리뷰 대상

`GET /api/v1/barrier-responses/{id}/supports`는 현재 NOT_TAKEN·최신 ROUTINE/NORMAL Safety·
현재 Barrier에서 승인 설정의 첫 지원 1개(없으면 0개 + NO_ELIGIBLE_SUPPORT)를 반환한다.
`POST /api/v1/support-action-plans`는 Idempotency-Key와 명시적 confirmed=true를 요구하고
서버가 현재 제안·버전·ACTIVE 중복을 재검증한 뒤 snapshot을 저장한다. 두 응답은 200/data다.
DTO·오류·#139 소비 계약은 [#194 부분 구현 계약](contracts/proposed/track-c-support-plan-api-194.md)을 따른다.
Plan 조회·완료·취소·follow-up은 이번 구현에 없으며 #194 전체 완료가 아니다.

## 공통 규칙

- Base path: `/api/v1`
- 요청·응답 형식과 오류 코드는 팀 공통 규칙을 따릅니다.
- 인증이 필요한 API는 권한 조건을 함께 기록합니다.

## 공통 오류 응답 형식

FastAPI/Starlette 처리 계층까지 도달한 `/api/v1/*` API 오류 응답은 아래 형식(`backend/app/core/errors.py`)을 따릅니다.

```json
{
  "code": "string",
  "message": "string",
  "details": [
    { "field": "string", "reason": "string", "rejected_value": null }
  ],
  "trace_id": "string"
}
```

- `trace_id`는 가장 바깥 요청 경계가 128-bit 무작위 hexadecimal로 생성해 `request.state.trace_id`에 저장하고, 모든 에러 핸들러가 이 값을 재사용합니다. 성공 응답 body에는 포함하지 않습니다.
- 성공·실패·기본 404·405·처리되지 않은 500을 포함한 모든 Backend HTTP 응답은 `X-Trace-Id` Header를 반환합니다. 오류 body의 `trace_id`와 Header는 항상 같습니다.
- `X-Validation-Run-Id: <uuid>`는 `ENV=local`, `RELEASE_VALIDATION_ALLOWED=true`인 `local-live-full`에서만 수용합니다. 형식 오류는 `400 HTTP_ERROR`, 미승인 환경은 `403 HTTP_ERROR`이며 인증·소유권 판단에는 사용하지 않습니다.
- 기존 `HTTPException` 기반 코드(`{"detail": "..."}`)도 전역 핸들러가 위 형식으로 자동 변환합니다. 이때 `code`는 `HTTP_ERROR`로 고정되고 `message`에 원래 `detail` 값이 들어갑니다.
- 예상치 못한 예외는 `code: INTERNAL_SERVER_ERROR`, 500으로 변환되며 내부 오류 내용은 노출하지 않습니다.
- 등록되지 않은 `/api/v1/*` 경로의 기본 404와 지원하지 않는 HTTP 메서드의 기본 405도 전역 핸들러가 공통 오류 형식으로 변환합니다. 이때 `code`는 `HTTP_ERROR`, `details`는 빈 배열입니다.
- Router endpoint와 FastAPI/Starlette 예외 처리 계층까지 도달하지 않고 `CORSMiddleware`가 직접 처리하는 CORS preflight 응답은 공통 오류 envelope 적용 대상이 아닙니다.

## Cache-Control

- `NoStoreMiddleware`가 `/api/v1/*` 전체 응답에 `Cache-Control: no-store`를 일괄 적용합니다.
- 적용 대상은 인증·사용자·처방·의료문서·OCR·가이드·채팅 API의 성공 응답과 오류 응답입니다.
- Router endpoint와 FastAPI/Starlette 예외 처리 계층까지 도달하지 않고 `CORSMiddleware`가 직접 처리하는 CORS preflight 응답은 이 정책의 대상이 아닙니다.

## CORS

- Backend API 서버는 로컬 개발 기준 `http://localhost:8000`에서 실행합니다.
- Frontend 개발 서버 origin은 `http://localhost:5173`으로 사용합니다.
- Frontend는 `VITE_API_BASE_URL=http://localhost:8000`으로 Backend API를 호출합니다.
- Backend는 `CORS_ALLOWED_ORIGINS=http://localhost:5173`을 허용 origin으로 사용합니다.
- `CORSMiddleware`가 `CORS_ALLOWED_ORIGINS` 환경변수(콤마로 구분된 origin 목록)를 기준으로 허용 origin을 관리합니다.
- 브라우저가 상관관계 값을 읽을 수 있도록 `X-Trace-Id`를 CORS exposed header로 제공합니다.
- `GET /api/v1/jobs/{job_id}`가 `RETRY_WAIT`에서 반환하는 `Retry-After`도 CORS exposed header로 제공합니다 — 없으면 cross-origin Frontend가 응답은 받아도 그 값을 읽지 못합니다.
- CORS preflight는 실제 API 처리 이전에 응답될 수 있으므로 `/api/v1/*` 공통 오류 envelope와 `no-store` 검증 범위에서 제외합니다.
- 단, 가장 바깥 trace 경계가 preflight도 감싸므로 preflight 응답에도 `X-Trace-Id`는 포함됩니다.

## API 목록

현재 등록된 Router endpoint의 요약입니다. 상세 요청·성공 응답 DTO는 FastAPI OpenAPI와 Pydantic DTO를 함께 확인하고, 오류 `code`와 HTTP 상태 의미는 관련 계약 문서를 기준으로 합니다.

| 영역 | Method | Path | 성공 상태 |
| --- | --- | --- | ---: |
| 인증 | `POST` | `/api/v1/auth/signup` | `201` |
| 인증 | `POST` | `/api/v1/auth/login` | `200` |
| 인증 | `GET` | `/api/v1/auth/token/refresh` | `200` |
| 인증 | `POST` | `/api/v1/auth/logout` | `200` |
| 인증 | `POST` | `/api/v1/auth/account/withdrawal` | `200` |
| 사용자 | `GET` | `/api/v1/users/me` | `200` |
| 사용자 | `PATCH` | `/api/v1/users/me` | `200` |
| 사용자 동의 | `GET` | `/api/v1/users/me/consents` | `200` |
| 사용자 동의 | `PUT` | `/api/v1/users/me/consents/{purpose}` | `200` |
| OCR 동의 | `GET` / `POST` / `DELETE` | `/api/v1/users/me/consents/OCR` | `200` |
| 의료문서 | `POST` | `/api/v1/documents` | `201` |
| OCR 실행 | `POST` | `/api/v1/documents/{document_id}/ocr-jobs` | `202` |
| 처방 확정 | `POST` | `/api/v1/documents/{document_id}/prescription` | `201` |
| 의료문서 | `GET` | `/api/v1/documents/{document_id}/file` | `200` |
| OCR | `GET` | `/api/v1/ocr-jobs/{domain_id}` | `200` |
| OCR 검수 | `PATCH` | `/api/v1/extracted-fields/{field_id}` | `200` |
| OCR 검수 | `POST` | `/api/v1/ocr-jobs/{job_id}/manual-medications` | `201` |
| 처방 | `GET` | `/api/v1/prescriptions/latest` | `200` |
| 처방 | `PATCH` | `/api/v1/prescriptions/{prescription_id}` | `200` |
| 처방 | `GET` | `/api/v1/prescriptions/{prescription_id}` | `200` |
| 가이드 | `GET` | `/api/v1/prescriptions/{prescription_id}/guide` | `200` |
| 채팅 | `GET` | `/api/v1/prescriptions/{prescription_id}/chat-session` | `200` |
| 채팅 | `POST` | `/api/v1/prescriptions/{prescription_id}/chat-sessions` | `201` |
| 채팅 | `GET` | `/api/v1/chat-sessions/latest` | `200` |
| 채팅 | `POST` | `/api/v1/chat-sessions` | `201` |
| 가이드 | `POST` | `/api/v1/guides` | `201` |
| 가이드 | `GET` | `/api/v1/guides/{guide_id}` | `200` |
| 채팅 | `GET` | `/api/v1/chat-sessions/{session_id}/messages` | `200` |
| 채팅 | `POST` | `/api/v1/chat-sessions/{session_id}/messages` | `201` |
| Job | `GET` | `/api/v1/jobs/{job_id}` | `200` |
| Candidate | `GET` | `/api/v1/medication-candidate-searches/{prescription_version_medication_id}` | `200` |
| Candidate | `POST` | `/api/v1/medication-candidates/confirm` | `200` |
| Candidate | `POST` | `/api/v1/medication-candidates/reject` | `200` |

현재 Guide POST/GET은 동일한 `GuideResponse.data`를 사용한다. 기존 `content`, `model_name`, `prompt_version` 필드를 유지하면서 canonical runtime release 결과가 저장된 Guide에는 `release_decision`, `release_is_current`, `fallback_code`, `fallback_text`, `citations[]`를 함께 반환한다. `citations[]`의 공개 필드는 `source_type`, `source_code`, `source_version`, `locator`, `display_order`뿐이며 내부 authorization identity와 score/rank/confidence/raw source는 노출하지 않는다. legacy Guide는 release 필드가 `null`, `citations=[]`이고 기존 `content`는 그대로 유지된다.

runtime `STALE`은 prescription version currentness가 통과한 terminal 결과이므로 POST `201`/GET `200`, `content=null`, `release_is_current=false`, approved fallback, 빈 citations로 복원한다. active prescription version mismatch는 runtime STALE과 별개로 기존 `409 PRESCRIPTION_VERSION_CONFLICT`를 유지한다. 실제 canonical runtime callable 연결과 미래 `202 + JobStatusResponse` 전환은 아직 구현 범위가 아니다.

`PATCH /api/v1/prescriptions/{prescription_id}`는 처방 row를 잠근 뒤 새 Version 생성과 함께 이전
Version의 `PENDING`·`PROCESSING`·`RETRY_WAIT` Job을 `STALE`, 미발행·예약 Outbox를 `CANCELLED`,
`RUNNING`·`READY` Candidate Search를 `INVALIDATED_INPUT_CHANGED`로 같은 transaction에서 전환한다.
이전 Version의 Guide·Chat 직접 조회·메시지 전송은 `409 PRESCRIPTION_VERSION_CONFLICT`로 거부하고,
처방별 최신 Guide·Chat 재접속 조회에서는 이전 Version 결과를 반환하지 않는다. 완료된 이전 Version
Job의 상태와 provenance는 보존하지만 `result_url`은 `null`이다.

Candidate 조회·확정·거절 API(#172)는 라우트·DTO·service adapter까지 구현되어 있지만, `PUBLIC_TRACK_F_ENABLED` 환경변수(기본값 `false`)로 게이트됩니다. 비활성 환경에서는 조회·확정·거절 endpoint가 인증만 통과하면 도메인 조회 이전에 `503 SERVICE_UNAVAILABLE`(`reason: PUBLIC_TRACK_F_DISABLED`)로 fail-closed됩니다. Search 생성 endpoint는 아직 resolver/index 연결 전 stub이며 `503 SERVICE_UNAVAILABLE`로 닫혀 있습니다. RAG-11 UI·RAG-12 Preflight·E2E·외부 승인 전에는 이 값을 `true`로 바꾸지 않습니다. 계약 상세는 [MFDS 공식 의약품 식별·Candidate 계약 v1](./contracts/targets/post-mvp-1/medication-identification-v1.md)을 따릅니다.

## Candidate API

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/medication-candidate-searches` | `202 Accepted` | Candidate Search 생성 목표 route입니다. 현재는 resolver/index 연결 전 stub으로 `503 SERVICE_UNAVAILABLE`을 반환합니다. |
| `GET` | `/api/v1/medication-candidate-searches/{prescription_version_medication_id}` | `200 OK` | 활성 Prescription Version 약제의 최신 Candidate Search 공개 상태를 조회합니다. |
| `POST` | `/api/v1/medication-candidates/confirm` | `200 OK` | 화면에 표시된 Candidate Result를 사용자가 확정합니다. |
| `POST` | `/api/v1/medication-candidates/reject` | `200 OK` | 화면에 표시된 Candidate Result를 사용자가 거절합니다. |

`confirm` / `reject` 요청에는 `Idempotency-Key` header가 필수입니다. 새 약물 확인·거절 시도마다 새 key를 만들고, 같은 요청을 재시도할 때는 같은 key를 재사용합니다. 같은 key로 다른 body를 보내면 `409 IDEMPOTENCY_KEY_CONFLICT`입니다. Search 생성과 조회는 `Idempotency-Key`를 요구하지 않습니다.

조회 응답의 `data.status`는 `RUNNING | READY | AMBIGUOUS | NO_CANDIDATE | INGREDIENT_ONLY | INVALID_INPUT | INVALIDATED_INPUT_CHANGED | INVALIDATED_USER_REJECTED | EXPIRED | FAILED | CONSUMED`입니다. `READY`에서만 `candidate_search_result_id`와 `candidate`가 채워질 수 있고, 그 외 상태에서는 둘 다 `null`입니다. 공개 Candidate DTO는 `product_name`, `strength_text`, `dosage_form`, `manufacturer_name`, `product_status`만 포함하며 내부 `score`, `rank`, Top-K, `query_digest`, `candidate_count`, `status_reason`은 노출하지 않습니다.

### 주요 오류

| 상태 | `code` | 설명 |
| ---: | --- | --- |
| `400` | `IDEMPOTENCY_KEY_REQUIRED` | `confirm` / `reject` 요청에 `Idempotency-Key` header가 없거나 빈 값입니다. |
| `400` | `IDEMPOTENCY_KEY_INVALID` | `Idempotency-Key`가 길이 또는 허용 문자 규칙을 만족하지 않습니다. |
| `404` | `PRESCRIPTION_MEDICATION_NOT_FOUND` | 요청한 처방 약제가 없거나 인증 사용자의 SELF Profile 소유가 아닙니다. |
| `404` | `CANDIDATE_SEARCH_NOT_FOUND` | Candidate Search 또는 Result가 없거나 인증 사용자가 접근할 수 없습니다. |
| `409` | `CANDIDATE_SEARCH_STALE` | Candidate Search가 만료·입력 변경·소비 등으로 더 이상 확인·거절 대상이 아닙니다. |
| `409` | `IDENTIFICATION_CONTEXT_STALE` | 현재 구현에서는 기존 Identification이 이미 존재해 신규 Identification을 저장하지 않는 경우입니다(`details.reason=IDENTIFICATION_ALREADY_EXISTS`). Runtime Bundle·Candidate Index currentness 불일치 발생 조건은 #168/#181 연결 후 추가합니다. |
| `409` | `IDEMPOTENCY_KEY_CONFLICT` | 같은 `Idempotency-Key`로 이전과 다른 요청 body가 접수되었습니다. |
| `503` | `SERVICE_UNAVAILABLE` | `PUBLIC_TRACK_F_ENABLED=false`이거나 Search 생성 stub이 아직 공개되지 않은 상태입니다. |

Frontend는 `PUBLIC_TRACK_F_ENABLED=false` 기본 상태에서 실제 UI 연결이 막히는 것을 전제로 해야 합니다. RAG-11에서 후보 표시, 직접 입력 전환, 재업로드 전환, 오류 CTA와 gate 해제 조건을 별도 화면 범위로 연결합니다.

OCR 실행 endpoint는 `202 Accepted`를 반환하며, 현재 구현은 공통 Job 접수입니다. 같은 요청에서는 CLOVA OCR을 호출하지 않고 `AI_JOB`, `IDEMPOTENCY_RECORD`, `OUTBOX_EVENT`, `OCR_JOB` placeholder를 같은 transaction에 저장한 뒤 `JobStatusResponse`를 반환합니다. 실제 OCR 실행은 Worker가 처리합니다.

OCR 접수 요청에는 `Idempotency-Key` header가 필수입니다. 키는 16~255자의 ASCII 영숫자와 `-._:`만 허용하며, 원문 값은 저장하지 않고 HMAC digest만 저장합니다.

OCR 외부 처리 동의는 `user_consent`의 `purpose=OCR` 최신 row로 판정합니다. `GET`은
`status`(`MISSING`/`GRANTED`/`WITHDRAWN`), `effective`, `reason`,
`current_policy_version`, `accepted_policy_version`, `granted_at`, `withdrawn_at`을 `data`에 반환합니다.
`POST`는 `{"policy_version":"현재 버전"}`을 받으며 버전이 다르면 `409 CONSENT_POLICY_MISMATCH`입니다.
`DELETE`는 기존 버전을 보존해 철회하며 row가 없으면 미동의를 반환합니다. 정책 버전이 설정되지
않으면 조회·등록·외부 처리는 `503 CONSENT_POLICY_UNAVAILABLE`로 차단하지만 기존 동의의 철회는
허용합니다. 저장소 조회 실패는 `503 CONSENT_LOOKUP_FAILED`로 닫습니다. 최종 안내 문구·정책
버전은 아직 확정되지 않았습니다.

| 상태 | `code` | 발생 상황 |
| ---: | --- | --- |
| `400` | `IDEMPOTENCY_KEY_REQUIRED` | `Idempotency-Key` header가 없거나 빈 값입니다. |
| `400` | `IDEMPOTENCY_KEY_INVALID` | `Idempotency-Key`가 길이 또는 허용 문자 규칙을 만족하지 않습니다. |
| `409` | `IDEMPOTENCY_KEY_CONFLICT` | 같은 key로 이전과 다른 요청 지문이 접수되었습니다. |
| `409` | `OCR_JOB_ALREADY_PROCESSING` | 같은 문서에 대해 진행 중인 OCR Job이 있습니다. |
| `409` | `CONCURRENT_UPDATE_IN_PROGRESS` | 같은 문서의 OCR 접수 또는 다른 수정 요청이 처리 중이라 문서 row lock을 획득하지 못했습니다. |
| `403` | `CONSENT_REQUIRED` | 현재 OCR 동의가 없거나 철회·버전 불일치여서 접수하지 않습니다. |
| `503` | `CONSENT_LOOKUP_FAILED` / `CONSENT_POLICY_UNAVAILABLE` | 동의를 확인할 수 없어 접수하지 않습니다. |

`GET /api/v1/jobs/{job_id}`(공통 Job 상태 조회)는 [비동기 Job 계약 v1](./contracts/targets/post-mvp-1/async-job-v1.md) 목표 중 조회 경로가 구현된 현재 API입니다(#148).

### 구현했지만 라우트 등록을 보류한 API

OCR·Guide 재접속 복구 GET(`GET /api/v1/documents/{document_id}/ocr-jobs`, `GET /api/v1/prescriptions/{prescription_id}/guides`)은 서비스 로직(`JobStatusService.rediscover_ocr_job`/`rediscover_guide_job`)과 그 테스트까지는 구현되어 있지만, 라우트로는 등록하지 않았습니다. OCR 접수는 `accept_job()`에 연결되어 공통 Job이 생성되지만, 클라이언트는 접수 응답의 `status_url`을 그대로 polling하면 되므로 문서 기준 rediscovery 라우트 노출은 별도 계약 검토 후 진행합니다. Guide rediscovery는 Guide 접수가 비동기로 전환되는 시점에 함께 검토합니다.

두 도메인 모두 `ai_job_id` 영속 매핑(OCR은 #212의 `ocr_job.ai_job_id`, Guide는 같은 목적의 `guide.ai_job_id`)을 갖추고 있어, Outbox 30일 보존과 Job 90일 보존 사이의 31~90일 구간에서도 rediscovery가 값을 찾을 수 있습니다(#148 네 번째 리뷰 지적 — 접수 연결 전에 미리 반영).

위 보류 대상과 별개로, `GET /api/v1/prescriptions/latest`, `GET /api/v1/prescriptions/{prescription_id}/guide`(단수형), `GET /api/v1/prescriptions/{prescription_id}/chat-session`(단수형)은 실제로 등록되어 있습니다(#295). 로그아웃·재로그인 등으로 Frontend가 `prescription_id`/`guide_id`/`session_id`를 잃어버렸을 때, Job 상태나 `ai_job_id`와 무관하게 소유권 기준으로 가장 최근 확정 처방과 그 처방의 Guide·활성 Chat session을 다시 조회하기 위한 임시 rediscovery입니다. Chat session 조회는 기존 활성 세션이 없으면 새 세션을 만들지 않고 `404 CHAT_SESSION_NOT_FOUND`를 반환하며, Frontend는 이때만 기존 `POST /prescriptions/{prescription_id}/chat-sessions` 생성 흐름으로 폴백합니다. Guide/Chat 생성이 아직 동기(one-cycle)라 위 Job 기반 보류 대상과는 목적이 다르며, Guide/Chat 접수가 비동기로 전환되면 Job 기반 rediscovery 계약으로 대체될 수 있습니다.

## 인증과 사용자

회원가입, 로그인, 내 정보 수정의 `email` 입력은 `EmailStr`, 최대 40자 기준으로 검증합니다.

### 회원가입

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/auth/signup` | `201 Created` | MVP 계정을 생성합니다. |

요청 body는 MVP 계정 필드와 선택 목적별 동의 목록을 받습니다.

```json
{
  "name": "홍길동",
  "email": "user@example.com",
  "password": "Password123!",
  "consents": [
    {"purpose": "OCR"},
    {"purpose": "GUIDE"}
  ]
}
```

- `name`, `email`, `password`는 모두 필수입니다.
- `SIGNUP_EMAIL_VERIFICATION_REQUIRED=true`일 때만 회원가입은 같은 정규화 이메일의 `SIGNUP` 이메일 인증 완료 기록을 요구합니다. 기본값은 `false`이며, #494 운영 Email Provider와 Frontend 인증 UI가 함께 승인되기 전까지 기존 회원가입 흐름을 유지합니다. Gate가 켜진 상태에서 인증이 없거나 인증 완료 기록의 `expires_at`이 지난 경우 `409 EMAIL_VERIFICATION_REQUIRED`, `details[].field=email`, `reason=EMAIL_VERIFICATION_REQUIRED`를 반환합니다.
- `consents`는 선택 필드입니다. 생략하거나 빈 배열이면 회원가입은 성공하고 목적별 동의 row를 만들지 않습니다.
- `consents[].purpose`는 `OCR`, `GUIDE`, `CHAT`, `NOTIFICATION`만 허용하며 같은 목적은 한 번만 보낼 수 있습니다.
- 클라이언트는 `policy_version`이나 `status`를 보내지 않습니다. 서버가 해당 목적의 현재 policy version으로 선택된 목적을 `GRANTED` 저장합니다.
- 선택한 목적의 현재 policy version이 설정되어 있지 않으면 `503 CONSENT_POLICY_UNAVAILABLE`로 거부합니다.
- `password`는 8~72자이며 대문자, 소문자, 숫자, 특수문자를 각각 1개 이상 포함해야 합니다.
- `gender`, `birthday`, `phone_number` 등 가입 후 추가 정보 입력 대상 필드는 회원가입 요청에서 허용하지 않습니다.
- MVP 범위 밖 필드가 포함되면 공통 `422 VALIDATION_FAILED` 응답을 반환합니다.

### 내 정보 조회·수정

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `GET` | `/api/v1/users/me` | `200 OK` | 로그인 사용자의 정보를 조회합니다. |
| `PATCH` | `/api/v1/users/me` | `200 OK` | 사용자의 기본 계정·프로필 정보를 수정합니다. |

- 가입 직후 `gender`, `birthday`, `phone_number`는 `null`일 수 있습니다.
- `PATCH /api/v1/users/me`는 `name`, `email`, `phone_number`, `birthday`, `gender`를 수정 대상으로 받습니다.
- 생략한 필드는 기존 값을 유지합니다.
- `phone_number`, `birthday`, `gender`는 `null`로 보내면 미입력 상태로 초기화합니다.
- `phone_number`는 010으로 시작하는 11자리 숫자만 허용합니다. 공백 문자열, 구분자(`-`), 자릿수 부족/초과, 지원하지 않는 prefix는 `422 VALIDATION_FAILED`입니다.
- 다른 사용자와 같은 `phone_number`가 DB unique 제약과 충돌하면 `409 CONFLICT`, `details[].field=phone_number`, `reason=ALREADY_EXISTS`를 반환합니다. 별도 휴대폰 번호 중복확인 API는 이번 범위에 포함하지 않습니다.
- `birthday`는 `YYYY-MM-DD` 날짜 문자열이며 미래 날짜는 `422 VALIDATION_FAILED`입니다.
- `gender`는 `MALE`, `FEMALE`, `null`만 허용합니다.
- 휴대폰 번호 SMS 인증·중복 확인, 회원가입 필수 입력, Frontend 입력 UI 연결은 이번 Backend 계약 범위에 포함하지 않습니다.

## 목적별 동의 상태

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `GET` | `/api/v1/users/me/consents` | `200 OK` | 로그인 사용자의 `OCR`, `GUIDE`, `CHAT`, `NOTIFICATION` 최신 동의 상태를 조회합니다. |
| `PUT` | `/api/v1/users/me/consents/{purpose}` | `200 OK` | 로그인 사용자의 목적별 최신 동의 상태를 `GRANTED` 또는 `WITHDRAWN`으로 저장합니다. |

`purpose`는 `OCR`, `GUIDE`, `CHAT`, `NOTIFICATION`만 허용합니다. 요청 body는 `status`(`GRANTED` 또는 `WITHDRAWN`)와 `policy_version`(1~100자)을 받습니다. `policy_version`은 해당 목적의 현재 policy version과 일치해야 하며, 불일치하면 `422 VALIDATION_FAILED`, `details[].field=policy_version`, `reason=POLICY_VERSION_MISMATCH`로 거부합니다. 응답은 목적별 `status`, 저장된 `policy_version`, 서버의 `current_policy_version`, `is_granted`, `granted_at`, `withdrawn_at`, `updated_at`을 반환합니다. row가 없는 목적은 `status=null`, `policy_version=null`, `current_policy_version=<현재 목적별 version>`, `is_granted=false`로 반환해 미동의와 명시 철회를 구분합니다. `is_granted=true`는 저장 상태가 `GRANTED`이고 저장된 `policy_version`이 `current_policy_version`과 일치할 때만 사용합니다.

OCR 목적은 전용 경로 `/api/v1/users/me/consents/OCR`에서 `GET` / `POST` / `DELETE`도 제공합니다. 전용 `POST`는 현재 `OCR_CONSENT_POLICY_VERSION`과 요청 `policy_version`이 일치할 때만 `GRANTED`를 저장하고, 불일치하면 `409 CONSENT_POLICY_MISMATCH`를 반환합니다. 목적별 공통 `PUT /api/v1/users/me/consents/OCR`의 version 불일치는 기존 목적별 API 계약대로 `422 VALIDATION_FAILED`, `reason=POLICY_VERSION_MISMATCH`입니다. `OCR_CONSENT_POLICY_VERSION`이 빈 문자열이면 신규 OCR 동의는 전용 `POST`와 공통 `PUT` 모두 `503 CONSENT_POLICY_UNAVAILABLE`로 거부합니다. 다만 기존 OCR 동의 철회는 허용하며, 전용 `DELETE`는 기존 저장 `policy_version`을 보존해 `WITHDRAWN`으로 전환합니다. 목적별 공통 `PUT` 철회는 기존 OCR row가 있고 요청 `policy_version`이 기존 저장 `policy_version`과 일치할 때만 허용합니다.

이 API는 PD-207의 목적별 최신 동의 상태 저장·조회·변경 경로입니다. OCR 목적의 접수 Gate, Worker 실행 직전 재검사, `CONSENT_REQUIRED`, OCR `CONSENT_WITHDRAWN` 차단 저장은 #505에서 연결됐습니다. Guide 동기 생성 Gate는 `POST /api/v1/guides`에서 처방 소유권 확인 후 Provider 호출·Guide row 생성 전에 `purpose=GUIDE` 최신 동의 row로 검사합니다. Chat 동기 메시지 Gate는 `POST /api/v1/chat-sessions/{session_id}/messages`에서 세션 소유권·처방 version currentness 확인 후 메시지 저장·Provider 호출 전에 `purpose=CHAT` 최신 동의 row로 검사합니다. Notification 실행 Gate는 #621에서 앱 내부 게시 직전과 Web Push 전송 직전에 `purpose=NOTIFICATION` 최신 동의 row로 검사합니다. OCR 최종 정책 문구·version 승인은 후속 구현 범위입니다.

### 토큰 갱신·로그아웃

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `GET` | `/api/v1/auth/token/refresh` | `200 OK` | httponly `refresh_token` 쿠키를 검증하고 새 access token과 **새 refresh token(rotation)**을 발급해 쿠키를 교체합니다. |
| `POST` | `/api/v1/auth/logout` | `200 OK` | 현재 사용자의 세션 무효화 카운터를 증가시키고 `refresh_token` 쿠키를 삭제합니다. |
| `POST` | `/api/v1/auth/account/withdrawal` | `200 OK` | `ACCOUNT_WITHDRAWAL_REQUEST_ENABLED=true`에서만 현재 비밀번호 재인증과 `confirmed=true` 최종 확인 후 계정 이용 종료와 합성 데모 임시 정책 기준 삭제·보존 처리를 수행합니다. |

- access token과 refresh token에는 발급 시점의 `token_version`이 포함됩니다.
- 인증된 요청과 토큰 갱신은 DB의 현재 사용자 상태를 다시 확인합니다.
- `account_status != ACTIVE`, `is_active=false`, 또는 토큰의 `token_version`이 DB의 `user.token_version`과 다르면 `401 INVALID_TOKEN`을 반환합니다.
- 로그아웃 성공 후 기존 access token으로 보호 API를 호출하거나 기존 refresh token으로 재발급을 시도하면 `401 INVALID_TOKEN`을 반환합니다.
- 현재 구현은 기기·세션 단위 로그아웃을 구분하지 않습니다. 한 기기에서 로그아웃하면 같은 사용자의 기존 access/refresh token이 함께 무효화됩니다.
- refresh token은 매 갱신마다 새 값으로 교체되며(rotation), 절대 만료(로그인 시점 기준)는 rotation으로 늘어나지 않습니다. 이미 교체돼 무효해진 refresh token이 다시 제출되면 탈취 의심 신호로 간주해 그 사용자의 모든 세션을 강제로 무효화합니다.

### 회원탈퇴 요청 접수

`POST /api/v1/auth/account/withdrawal`은 인증된 현재 사용자 본인만 대상으로 합니다. `ACCOUNT_WITHDRAWAL_REQUEST_ENABLED=false` 기본 상태에서는 `503 SERVICE_UNAVAILABLE`, `details[].field=account_withdrawal`, `reason=ACCOUNT_WITHDRAWAL_REQUEST_DISABLED`로 fail-closed되며, 계정 상태와 `account_deletion_request`를 변경하지 않습니다. 요청 body에는 `password`와 `confirmed`만 허용하며, 다른 `user_id`를 지정할 수 없습니다.

```json
{
  "password": "Password123!",
  "confirmed": true
}
```

- `password`는 현재 비밀번호로 재인증합니다. 실패하면 `401 UNAUTHORIZED`를 반환하고 계정 상태, token, `account_deletion_request`를 변경하지 않습니다.
- `confirmed`는 반드시 `true`여야 합니다. `false`이면 `422 VALIDATION_FAILED`, `details[].field=confirmed`, `reason=CONFIRMATION_REQUIRED`를 반환하고 저장하지 않습니다.
- 성공하면 같은 transaction에서 `account_status=WITHDRAWAL_REQUESTED`, `is_active=false`, `withdrawal_requested_at`, `token_version + 1`, `account_deletion_request.status=PENDING`을 만든 뒤 합성 데모 임시 정책 기준 삭제·보존 처리를 수행합니다.
- 삭제·보존 처리가 성공한 경우 원래 이메일·이름·전화번호·생년월일·성별과 처방전 원본, OCR 결과, 사용자별 약물 식별 결과, Guide/Chat 입력·결과, 로그인 세션·Push token을 제거하고, 기존 사용자 row는 재가입 충돌을 막지 않는 익명 `WITHDRAWN` 상태로 남깁니다. `account_deletion_request`는 요청 ID, 상태, 요청/시작/완료 시각, 실패 코드만 보존하며 이메일이나 건강정보 원문을 저장하지 않습니다.
- 삭제·보존 처리가 성공한 응답은 `{"detail":"회원탈퇴가 완료되었습니다."}`이며, `refresh_token` 쿠키를 삭제합니다. 삭제·보존 처리 실패 시 `account_status=WITHDRAWAL_REQUESTED` 접근 차단과 `account_deletion_request.status=FAILED`, `last_error_code=DEMO_DELETION_FAILED`를 커밋하고 `{"detail":"탈퇴 요청 처리에 실패했습니다. 관리자 확인이 필요합니다."}`를 반환합니다. 경쟁 요청이나 재요청이 이미 `FAILED` 요청을 확인한 경우에도 완료 응답으로 바꾸지 않습니다. 부분 파일 삭제 뒤 재처리할 때 이미 없는 원본 파일은 이미 제거된 것으로 간주하고, `STORAGE_DIR` 밖 `object_key`나 삭제/DB 정리 실패는 완료로 전이하지 않습니다.
- 재인증 rate limit/lockout은 현재 로그인과 동일하게 별도 제한이 없으며, 정확한 제한 정책은 Backend/Security 후속 이슈에서 다룹니다.
- 이 삭제·보존 기준은 합성 데이터 기반 데모 임시 정책입니다. 실제 사용자 대상 Production 공개와 법정 보존/백업 파기 운영 정책은 PM/Privacy 승인 및 외부 공개 승인 범위와 분리합니다.

### 회원가입 이메일 인증

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/auth/email-verification/request` | `200 OK` | 회원가입 전 이메일 인증 안내를 요청합니다. 별도 이메일 중복 확인 API가 아니며, 이미 가입된 이메일이거나 쿨다운 중이어도 같은 성공 응답을 반환합니다. `verification_token`은 `LOCAL` 환경에서만 채워집니다. |
| `POST` | `/api/v1/auth/email-verification/confirm` | `200 OK` | 이메일과 원문 token을 검증하고, 같은 이메일·목적의 유효 token을 인증 완료 처리합니다. |

`SIGNUP_EMAIL_VERIFICATION_REQUIRED=true`일 때 회원가입 요청은 `POST /api/v1/auth/email-verification/confirm`으로 완료된 같은 정규화 이메일의 `SIGNUP` 인증 기록을 요구합니다. 인증 완료 기록이 없거나 인증 완료 기록의 `expires_at`이 지난 경우 `POST /api/v1/auth/signup`은 `409 EMAIL_VERIFICATION_REQUIRED`, `details[].field=email`, `reason=EMAIL_VERIFICATION_REQUIRED`를 반환합니다. 기본값은 `false`이며, #494 운영 Email Provider와 Frontend 인증 UI가 함께 승인되기 전까지 기존 회원가입 흐름을 유지합니다.

`POST /api/v1/auth/email-verification/confirm`의 token 오류는 `422 VALIDATION_FAILED`, `details[].field=token`, `reason=EMAIL_VERIFICATION_TOKEN_INVALID`입니다. 상세 스펙은 [회원가입·사용자 정보 계약의 회원가입 이메일 인증 절](./contracts/current/user-account.md#회원가입-이메일-인증431)을 따릅니다.

### 비밀번호 재설정

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/auth/password-reset/request` | `200 OK` | 계정 존재 여부와 무관하게 항상 같은 응답을 반환합니다. 원문 token은 `EmailSender` adapter 호출 경계까지만 전달하며, `reset_token`은 `LOCAL` 환경에서만 채워집니다. |
| `POST` | `/api/v1/auth/password-reset/confirm` | `200 OK` | 유효한 token으로 비밀번호를 변경하고 기존 세션을 전부 무효화합니다. 새 토큰은 발급하지 않으며 재로그인이 필요합니다. |

상세 스펙(오류 코드, lock 순서, 보안 규칙)은 [회원가입·사용자 정보 계약의 비밀번호 재설정 절](./contracts/current/user-account.md#비밀번호-재설정206-pd-206-결정-3)을 따릅니다.

이메일 발송은 `EmailSender` adapter 뒤에 둡니다. `EMAIL_PROVIDER=noop`은 local/test 기본값으로 실제 메일을 보내지 않습니다. Production/Staging 발송은 `EMAIL_PROVIDER=smtp`와 `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS=true`를 배포 Secret으로 주입해야 하며, TLS 없는 SMTP, 필수 설정 누락, non-local placeholder 값은 기동 검증에서 거부합니다. 회원가입 시 이메일 인증 완료 강제는 별도 gate(`#549`)에서 관리하며 이 발송 기반만으로 가입을 차단하지 않습니다. Provider 발송 실패는 공개 응답 상태·본문으로 계정 존재 여부가 드러나지 않도록 요청 응답 경계 밖에서 처리하며, 해당 요청에서 생성한 token은 재시도를 막지 않도록 정리합니다.

현재 외부 메일 발송은 token 저장·commit 이후 메모리 task로 예약합니다. API 응답은 SMTP 완료를 기다리지 않으며, 발송 지연이나 실패가 공개 응답 상태·본문을 바꾸지 않습니다. 정상 종료 중 task 추적·drain과 비정상 종료 시 영속 복구는 아직 제공하지 않으므로, token commit 뒤 프로세스가 종료되면 발송 또는 실패 cleanup이 유실될 수 있습니다. 이 경우 사용자는 동일 요청을 다시 보내 복구하며, 영속 outbox 도입은 별도 후속 판단으로 남깁니다.

## Post-MVP-1 목표 API — 미구현

아래 내용은 2026-08-27 Approved Contract Freeze v4의 목표 계약 중 아직 구현하지 않은 범위입니다. 현재 Router·OpenAPI 동작이 아닙니다. `GET /api/v1/jobs/{job_id}`와 OCR 접수 `POST /api/v1/documents/{document_id}/ocr-jobs`는 이미 구현되어 위 현재 API 목록으로 이동했습니다(#148). OCR·Guide 재접속 복구 GET은 서비스 로직까지는 구현했지만 라우트 등록을 보류했습니다 — 위 [구현했지만 라우트 등록을 보류한 API](#구현했지만-라우트-등록을-보류한-api)를 참고하세요. 남은 Guide/Chat 접수 POST는 실제 전환 PR에서 route, DTO, OpenAPI, migration, 구현과 계약·통합 테스트를 함께 갱신한 뒤 현재 API 목록으로 이동합니다.

| Method | Path | 목표 성공 상태 | 목표 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/guides` | `202 Accepted` | Guide Job 접수 |
| `POST` | `/api/v1/chat-sessions/{session_id}/messages` | `202 Accepted` | Chat Job 접수 |
| `GET` | `/api/v1/ocr-jobs/{domain_id}` | `200 OK` | 완료된 OCR 결과 조회 |
| `GET` | `/api/v1/guides/{domain_id}` | `200 OK` | 완료된 Guide 결과 조회 |
| `GET` | `/api/v1/chat-sessions/{session_id}/messages` | `200 OK` | 완료된 Chat 결과가 포함된 메시지 목록 조회 |

- 세 접수 POST에는 `Idempotency-Key`가 필요합니다.
- 목표 Job 상태는 `PENDING`, `PROCESSING`, `RETRY_WAIT`, `COMPLETED`, `FAILED`, `STALE`입니다.
- 성공은 `{"data": JobStatusResponse}`, 오류는 현재 top-level 공통 오류 형식을 사용합니다.
- 접수 응답의 `Location`과 `data.status_url`은 같은 Job 조회 URL을 가리킵니다.
- `RETRY_WAIT`의 HTTP `Retry-After`와 `data.retry_after_seconds`는 같은 값입니다.
- 같은 Chat session에는 non-terminal Job을 하나만 허용하고 다른 키의 중복 요청은 `409 CHAT_JOB_IN_PROGRESS`로 거부합니다.
- 결과는 Backend가 제공하는 opaque `result_url`로 조회하며 다른 사용자의 Job·결과는 `404`로 숨깁니다.

세부 목표는 [비동기 Job 계약](./contracts/targets/post-mvp-1/async-job-v1.md), [멱등성 계약](./contracts/targets/post-mvp-1/idempotency-v1.md), [Outbox·Stream 계약](./contracts/targets/post-mvp-1/outbox-stream-v1.md)을 따릅니다. 계약 파일의 존재는 구현 완료를 뜻하지 않습니다.

### Track B·C 목표 API 표면

아래 경로도 승인된 Post-MVP-1 목표 계약입니다. 승인 원본이 HTTP 성공 코드나 route·DTO를 고정하지 않은 쓰기 API는 구현자가 임의로 정하지 않습니다. 별도 Product Decision으로 경계를 확정한 뒤 route·DTO·OpenAPI·계약 테스트를 함께 제출합니다.

| Track | Method | Path | 목표 동작 |
| --- | --- | --- | --- |
| B | `GET` | `/api/v1/medication-occurrences?date=YYYY-MM-DD` | KST 날짜별 일정·occurrence·현재 Check-in 조회 |
| B | `PUT` | `/api/v1/prescription-version-medications/{prescription_version_medication_id}/schedule` | 일정 생성·변경 |
| B | `PATCH` | `/api/v1/prescription-version-medications/{prescription_version_medication_id}/schedule` | 일정 취소 |
| B | `PUT` | `/api/v1/medication-occurrences/{occurrence_id}/check-in` | #202 Draft 부분 구현: 생성·정정·snapshot 재현 (`200`), 책임 리뷰 대기 |
| B | `GET` | `/api/v1/medication-occurrences/{occurrence_id}/check-in-history` | 범위 승인 시 정정 이력 조회 |
| B | `POST` | `/api/v1/medication-occurrences/{occurrence_id}/reminders` | 앱 내부 재알림 1회 요청 |
| C | `POST` | `/api/v1/safety-assessments` | 구조화 증상 Safety assessment 저장 |
| C | `PUT` | `/api/v1/medication-checkins/{checkin_id}/barrier-response` | Barrier 응답 저장·정정 |
| C | `GET` | `/api/v1/barrier-responses/{id}/supports` | eligible Support 조회 |
| C | `POST` | `/api/v1/support-action-plans` | 실행계획 생성 |
| C | `GET` | `/api/v1/support-action-plans` | 저장된 실행계획 목록 조회 |
| C | `PATCH` | `/api/v1/support-action-plans/{id}` | 실행계획 변경 |
| C | `POST` | `/api/v1/support-action-plans/{id}/followups` | follow-up 저장 |

Track B·C 쓰기 API는 [멱등성 계약](./contracts/targets/post-mvp-1/idempotency-v1.md)의 동기 snapshot 재현 규칙을 따릅니다. 세부 요청·응답, revision과 오류 의미는 [Check-in 계약](./contracts/targets/post-mvp-1/checkin-v1.md)과 [Safety Result 계약](./contracts/targets/post-mvp-1/safety-result-v1.md)을 기준으로 합니다.

### #202 Check-in PUT — Draft 구현, Current 승격 전

기존 B3와 동기 멱등 서비스를 연결한 Check-in PUT만 이 브랜치에 등록했다.
[PD-202-20260910](./governance/decisions/2026-09-10-checkin-api-202.md)의 HTTP·DTO 제안은
책임 리뷰 대기이며 Track B 전체 완료 또는 Production 공개를 의미하지 않는다.

요청 예시(비식별 합성):

```json
{"status":"TAKEN","taken_at":"2026-09-10T03:00:00Z","expected_revision":0}
```

`Idempotency-Key`가 필요하다. 최초 생성·정정 모두 성공 status는 `200`이다.

```json
{
  "data": {
    "checkin_id": "66666666-6666-4666-8666-666666666666",
    "occurrence_id": "44444444-4444-4444-8444-444444444444",
    "status": "TAKEN",
    "taken_at": "2026-09-10T03:00:00Z",
    "revision": 1,
    "corrected": false
  }
}
```

정정은 현재 revision과 새 키를 사용한다. 같은 키·같은 지문은 최초 응답을 재현한다.
`reason_code`는 거부한다. 사용자 `UNCONFIRMED` 제출은
`422 CHECKIN_STATUS_NOT_USER_SETTABLE`, 다른 입력 오류는 `422 VALIDATION_FAILED`다.
서버 현재시각이 occurrence의 `scheduled_at`보다 이르면 기록을 저장하지 않고
`422 VALIDATION_FAILED`와 `details.reason=CHECKIN_BEFORE_SCHEDULED_AT`를 반환한다.
정확히 `scheduled_at`에 도달한 순간부터는 다른 조건을 충족하는 경우 기록할 수 있다.
없는 ID와 타 사용자 ID는 동일한 `404 MEDICATION_OCCURRENCE_NOT_FOUND`로 숨긴다.
`409 CHECKIN_REVISION_CONFLICT`, `OCCURRENCE_CANCELLED`, `IDEMPOTENCY_KEY_CONFLICT`와
snapshot cap 오류 `503 IDEMPOTENCY_RESPONSE_TOO_LARGE`는 공통 오류 형식을 사용한다.

날짜별 조회·일정 PUT/PATCH·history·backlog·Reminder route는 이번 부분 구현에 포함하지 않는다.
상세 사유와 후속 범위는 Decision과 [검증 기록](./validation/track-b/issue-202-checkin-api.md)을 따른다.

### Track E·F 목표 API 경계

- OCR 접수·조회 route는 공통 `OCR` Job 계약을 유지한다. OCR 결과 DTO에는 rule 정규화값, 비-RAG LLM 초안, 사용자 수정값과 확정값의 provenance와 version을 서로 덮어쓰지 않고 표현해야 한다.
- 처방 확정은 사용자 검수 revision·소유권을 확인하고 Prescription, 불변 Prescription Version과 Medication snapshot을 한 transaction에서 만든다. LLM 초안이나 미확정 OCR 값은 저장 입력으로 사용할 수 없다.
- Track F는 Candidate Search, 최대 1개 Candidate Result, 사용자 확인·거절과 append-only Identification을 제공한다. 자동 Guide는 Job 접수 전에 모든 활성 약제의 Identification Preflight를 통과해야 한다. Chat은 Identification 완료 전 최소 Safety Intake Job을 접수할 수 있고 `ROUTINE` 분기만 Identification Preflight 후 일반 RAG를 실행한다.
- Candidate Search는 `prescription_version_medication_id`에 귀속하고 `Idempotency-Key`를 요구하지 않는다. “맞아요” 요청은 `prescription_version_medication_id`·`candidate_search_result_id`와 `Idempotency-Key`, 거절 요청은 현재 `search_id`·`candidate_search_result_id`와 `Idempotency-Key`를 요구한다. Backend는 SELF `profile_id` 소유권·active version·후보 현재성·미소비 상태·Runtime Release Bundle 호환성을 전역 잠금 순서 안에서 검증한다.
- `AMBIGUOUS`, `NO_CANDIDATE`, `INGREDIENT_ONLY`, `INVALID_INPUT`은 내부 Top-K·score를 공개하지 않고 Identification을 만들지 않는다. Guide Preflight 실패는 `job_id` 없는 동기 `REVIEW_REQUIRED`다. Chat `ROUTINE` Preflight 실패는 이미 생성된 최소 Job에 승인된 제한 응답을 저장하며 AI Job 안에서 사용자 입력을 기다리지 않는다.
- Candidate Search·확인·거절의 요청·응답 DTO, 상태별 nullable, 공개 오류 의미와 복구 행동은 [MFDS 공식 의약품 식별·Candidate Target](./contracts/targets/post-mvp-1/medication-identification-v1.md)이 고정한다. 정확한 Route Template과 성공 HTTP status는 구현 OpenAPI에서 확정하되 Target의 필드·상태·오류 의미를 변경하지 않는다.
- `/api/v1/otc-products`, `/api/v1/otc-evaluations`, `/api/v1/otc-evaluations/{id}`는 폐기된 Track D 전용 표면이며 구현하지 않는다. OTC 질문은 기존 Chat 화면·세션·`CHAT` Job·RAG·Citation·Safety API 경로를 사용한다.
- Chat 자유 입력의 OTC 제품·성분·함량·제형을 안정적인 Rule 입력 Identity로 확정하는 애매함 처리·사용자 확인 전이는 아직 고정하지 않았다. [문서 권위의 구현 전 재결정 항목](./governance/post-mvp-1-document-authority.md#구현-전-재결정이-필요한-충돌)으로 추적하고, 확정 전에는 불충분한 입력으로 Rule 평가를 실행하지 않는다.

## 복약 챗봇

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/prescriptions/{prescription_id}/chat-sessions` | `201 Created` | 확정 처방에 대한 활성 채팅 세션을 생성합니다. |
| `GET` | `/api/v1/prescriptions/{prescription_id}/chat-session` | `200 OK` | 재접속 복구를 위해 확정 처방의 기존 활성 채팅 세션을 조회합니다. 세션이 없으면 생성하지 않고 `404 CHAT_SESSION_NOT_FOUND`를 반환합니다. |
| `POST` | `/api/v1/chat-sessions` | `201 Created` | 처방전 미등록 로그인 사용자의 일반 복약 상담 활성 세션을 생성합니다(`prescription_id=null`, `prescription_version_id=null`). |
| `GET` | `/api/v1/chat-sessions/latest` | `200 OK` | 본인 `SELF` 프로필의 기존 활성 일반 복약 상담 세션을 조회합니다. 세션이 없으면 생성하지 않고 `404 CHAT_SESSION_NOT_FOUND`를 반환합니다. |
| `GET` | `/api/v1/chat-sessions/{session_id}/messages` | `200 OK` | 세션의 USER·ASSISTANT 메시지를 순서대로 조회합니다. |
| `POST` | `/api/v1/chat-sessions/{session_id}/messages` | `201 Created` | USER 메시지 저장, AI 응답 생성, ASSISTANT 메시지 저장을 한 요청에서 완료합니다. |

`ChatSessionData`의 `prescription_id`와 `prescription_version_id`는 일반 세션에서 `null`인 nullable 필드입니다. 위 endpoint는 모두 공통 `/api/v1/*` `Cache-Control: no-store` 정책 대상입니다. Router endpoint와 FastAPI/Starlette 예외 처리 계층까지 도달하지 않고 CORS middleware가 직접 처리하는 preflight 응답은 공통 오류 envelope와 `no-store` 정책의 대상이 아닙니다.

### 메시지 전송

요청 body는 변경되지 않습니다.

```json
{
  "content": "합성 질문"
}
```

이 endpoint는 streaming이나 별도 결과 조회를 사용하지 않는 동기 one-cycle 계약을 유지합니다. AI 응답과 저장이 완료된 뒤 다음 body를 `201 Created`로 반환합니다. (`citations`는 Claim·Citation 검증 경로가 활성화된 경우 verified 목록 또는 `[]`, 비활성·레거시 경로에서는 `null`인 하위 호환 선택 필드이며, `GET /api/v1/chat-sessions/{session_id}/messages`의 각 `ASSISTANT` 메시지 항목에도 동일 선택 필드 `citations`가 포함됩니다.)

```json
{
  "data": {
    "user_message_id": "11111111-1111-4111-8111-111111111111",
    "assistant_message_id": "22222222-2222-4222-8222-222222222222",
    "session_id": "33333333-3333-4333-8333-333333333333",
    "generation_status": "COMPLETED",
    "content": "합성 답변",
    "model_name": "synthetic-model",
    "prompt_version": "chat-prompt-v6",
    "created_at": "2026-08-21T10:00:00Z",
    "completed_at": "2026-08-21T10:00:01Z",
    "citations": null
  }
}
```

Claim·Citation 검증 경로가 활성화된 경우 `citations` 항목은 아래 public-safe 필드만 노출합니다 (`knowledge_chunk_id`, `content_sha256`, `claim_kind`, `cited_text` 등 내부 필드는 제외):

```json
{
  "claim_key": "c1",
  "claim_text": "성인은 1일 1회 1정을 식후에 복용합니다.",
  "verdict": "SUPPORTED",
  "source_code": "MFDS_EDB",
  "source_version": "2026.11.01",
  "locator": "용법·용량 제1항",
  "display_order": 1
}
```

AI 생성 오류는 [공통 오류 응답 형식](#공통-오류-응답-형식)을 사용합니다.

| 상태 | `code` | `details.field` | `details.reason` |
| ---: | --- | --- | --- |
| `500` | `AI_RESPONSE_FAILED` | `assistant_message` | `OPENAI_RESPONSE_PROCESSING_FAILED` |
| `503` | `SERVICE_UNAVAILABLE` | `openai_api` | `OPENAI_API_ERROR` |
| `504` | `GATEWAY_TIMEOUT` | `openai_api` | `OPENAI_API_TIMEOUT` |

생성이 실패해 HTTP 오류를 반환해도 해당 USER 메시지와 `generation_status: FAILED`인 ASSISTANT 메시지를 한 쌍으로 저장합니다. 뒤이은 메시지 목록 조회는 USER의 질문과 `content: null`인 FAILED ASSISTANT를 함께 반환합니다.

### AI 데이터 경계

AI에는 현재 요청의 질문, 해당 세션에 연결된 확정 처방의 약물 정보와 `history` 배열만 전달합니다. `CHAT_HISTORY_CONTEXT_ENABLED`의 기본값은 `false`이며, 비활성화 상태이면 이전 대화를 조회하지 않고 빈 배열(`history: []`)을 전달합니다. Local은 `true`와 `false`를 허용하고 Staging은 `true`를 거부합니다. Issue #838 Accepted Decision과 `EXT-PRIV-003` 승인에 따라 Production에서는 기본값 `false`를 유지하면서 명시적으로 opt-in한 경우에만 `true`를 허용합니다. 활성화 시에도 동일 세션의 현재 질문 이전 완료 대화만 최대 3쌍 전달하며, 다른 세션의 대화는 엄격히 격리됩니다. 사용자·세션·처방·메시지 식별자, 처방전 이미지, OCR 원문과 미검수 데이터는 AI 경계를 넘지 않습니다.

### 동시 전송과 대기시간

같은 세션의 메시지 전송은 세션 row lock으로 직렬화합니다. 두 요청이 동시에 시작한 참고 시나리오에서 두 번째 요청의 지연은 `2 × T + M`입니다. `T`는 배포 환경의 OpenAI 전체 timeout, `M`은 애플리케이션 처리 여유입니다. 이 값은 참고 지연이지 최대 대기시간 계약이 아닙니다.

같은 세션에 세 개 이상의 요청이 겹치면 뒤 요청은 앞선 요청 수에 비례해 더 오래 대기합니다. 현재 설계는 동시 요청 수를 제한하지 않으므로 세 개 이상에 대한 유한한 end-to-end 최대시간을 보장하지 않습니다.

서로 다른 Chat session은 같은 처방에 속하더라도 Provider 호출을 병렬로 수행할 수 있습니다. Provider 호출
구간에는 처방 row lock을 유지하지 않으며, 결과 저장 직전에 생성 기준 `prescription_version_id`가
현재 `active_version_id`인지 처방 row를 잠가 다시 확인합니다. 호출 중 처방 정정이 commit되었다면 생성
결과를 저장하지 않고 ASSISTANT placeholder를 `PRESCRIPTION_VERSION_STALE` 실패 이력으로 남긴 뒤
`409 PRESCRIPTION_VERSION_CONFLICT`를 반환합니다.

이 결과 저장 직전 Prescription row lock은 transaction 범위 `lock_timeout = 3s`를 사용해 무한 대기를
방지합니다. timeout은 AI 오류로 변환하지 않으며 기존 DB 오류 경계대로 transaction을 rollback하고 공통
`500 INTERNAL_SERVER_ERROR`를 반환합니다.

DB lock wait timeout이 발생하면 공통 `500 INTERNAL_SERVER_ERROR`를 반환합니다. 잠금을 얻어 USER·ASSISTANT를 만들기 전에 transaction이 rollback되므로 새 메시지가 생성되지 않으며, 메시지 목록을 다시 조회해도 이전 결과와 같습니다.

## OCR 결과 조회

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `GET` | `/api/v1/ocr-jobs/{domain_id}` | `200 OK` | 완료된 OCR 작업과 추출 필드를 조회합니다. |

### OCR 작업 및 추출 필드 응답

OCR 작업 응답에는 OCR 엔진과 LLM 구조화 실행 정보를 포함합니다.

```json
{
  "data": {
    "job_id": "11111111-1111-4111-8111-111111111111",
    "document_id": "22222222-2222-4222-8222-222222222222",
    "ocr_status": "COMPLETED",
    "error_code": null,
    "error_message": null,
    "engine_name": "CLOVA_OCR",
    "model_version": null,
    "prompt_version": null,
    "llm_processing": "NOT_REQUESTED",
    "created_at": "2026-08-26T09:00:00Z",
    "completed_at": "2026-08-26T09:00:05Z",
    "fields": [
      {
        "field_id": "33333333-3333-4333-8333-333333333333",
        "field_type": "MEDICATION_NAME",
        "medication_index": 1,
        "raw_value": "복합정",
        "normalized_value": "복합정",
        "confirmed_value": null,
        "confidence_score": 0.99,
        "confirmation_status": "UNCONFIRMED",
        "normalization_version": "rule-v1",
        "source_location": {
          "page": 1,
          "bbox": [137.0, 627.0, 200.0, 20.0]
        }
      },
      {
        "field_id": "44444444-4444-4444-8444-444444444444",
        "field_type": "MEDICATION_STRENGTH",
        "medication_index": 1,
        "raw_value": "500mg/5mg",
        "normalized_value": null,
        "confirmed_value": null,
        "confidence_score": 0.99,
        "confirmation_status": "UNCONFIRMED",
        "normalization_version": null,
        "source_location": null
      }
    ]
  }
}
```
- `engine_name`은 실제 OCR 엔진 식별자입니다.
- `OCR_STRUCTURE_LLM_ENABLED=false`인 규칙 기반 구조화 경로에서는 `model_version`과 `prompt_version`이 `null`입니다.
- LLM 구조화가 실제 실행된 경우에만 실제 모델 ID와 프롬프트 버전을 기록합니다.
- `llm_processing`은 `APPLIED`(실제 실행), `SKIPPED_MINIMIZATION`(안전한 전송 범위를 만들지 못해
  LLM 생략), `NOT_REQUESTED`(LLM 기능 비활성), `null`(과거/미확인) 중 하나입니다. 현재 #458에서는
  검토된 약품명 selector가 없어 LLM 활성 설정에서도 `SKIPPED_MINIMIZATION`으로 안전하게 생략합니다.
- 현재 동의가 유효하지 않으면 완료된 과거 OCR 결과 조회·검수 수정·수동 약물 추가·처방 확정을
  `403 CONSENT_REQUIRED`로 차단합니다. 철회 후 결과의 보관·삭제 정책은 별도 결정입니다.
- `OCR_CONSENT_POLICY_VERSION`이 빈 문자열이면 OCR 접수 Gate는 `503 CONSENT_POLICY_UNAVAILABLE`로
  fail-closed 차단합니다. 이 상태는 신규 OCR 동의를 받을 수 없는 정책 미설정 상태이며, 기존 OCR 동의
  철회만 허용합니다.
- `raw_value`는 OCR 원문입니다. 사용자 입력용 빈 검수 필드에서는 `null`일 수 있습니다.
- `MEDICATION_NAME`의 `normalized_value`는 표기 정리용 참고값이며 `normalization_version`에는 정규화 규칙 버전을 기록합니다.
- LLM 경로의 `PRESCRIBED_DATE`에는 날짜 정규화 값과 `date-rule-v1`이 기록될 수 있습니다.
- `MEDICATION_STRENGTH`를 포함한 나머지 필드는 현재 정규화 값을 생성하지 않습니다.
- OCR 프롬프트 버전은 필드의 `normalization_version`이 아니라 OCR 작업의 `prompt_version`에 기록합니다.
- `confirmed_value`는 사용자가 확인하거나 수정한 최종 기준값이며 최종 처방에는 이 값만 사용합니다.
- `normalized_value`는 자동 처방 확정이나 의약품 동일성 판단에 사용하지 않습니다.
- `source_location`은 그 값이 추출된 원본 문서 영역입니다. `page`는 1부터 시작하고 `bbox`는
  `[x, y, width, height]` 순서이며, `x`·`y`는 사각형의 좌상단 모서리입니다.
- `source_location`의 좌표계는 **OCR Provider에 입력된 이미지의 픽셀 기준**입니다. 화면 표시 배율
  보정은 소비자 책임이며, 표시 크기와 입력 이미지 크기의 비율을 곱해 사용합니다.
- `source_location`은 전체가 `null`이거나 다섯 값(`page`와 `bbox` 4개)이 모두 채워진 상태 중
  하나입니다. 일부만 채워진 좌표는 저장·응답 어느 쪽에서도 나타나지 않습니다.
- 좌표를 제공하지 않는 필드(수동 입력, 빈 검수 필드, 좌표 없는 Provider 응답)는 `null`입니다.
  `null`인 필드에서는 원본 위치 강조를 제공하지 않습니다.
- 현재 엔진은 인식 응답의 첫 페이지만 사용하므로 `page`는 항상 `1`입니다.
- #809 결정에 따라 업로드 시점 EXIF 정규화본이 도입되면 좌표계 기준 이미지가 그 정규화본으로
  바뀝니다. 그 시점부터 검수 화면이 표시하는 이미지도 같은 정규화본이어야 하며, 정규화본이 없는
  기존 문서는 좌표 기반 강조를 제공하지 않습니다.

OCR 작업 응답의 `data`에는 실패 상태를 화면에서 안내할 수 있도록 `error_code`와 `error_message`를 함께 포함합니다.
외부 OCR 제공자의 원본 오류 메시지나 민감한 내부 예외 메시지는 그대로 노출하지 않고 Backend가 정의한 안전한 문구만 반환합니다.

## OCR 추출 필드 검수

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `PATCH` | `/api/v1/extracted-fields/{field_id}` | `200 OK` | OCR 추출 필드의 사용자 확인값을 저장합니다. |

### 요청

```json
{
  "confirmed_value": "복합정"
}
```
- 사용자는 자신이 소유한 의료문서의 추출 필드만 수정할 수 있습니다.
- 처방이 확정되기 전까지만 `confirmed_value`를 수정할 수 있습니다.
- 처방 확정 이후에는 확정 처방과 OCR 검수값의 불일치를 방지하기 위해 extracted-field PATCH를 거부합니다.
- 거부된 PATCH는 기존 `confirmed_value`를 변경하지 않습니다.

선택 필드의 OCR 값을 사용자가 제거하여 “값 없음”으로 확인할 때는
`confirmed_value`를 명시적인 `null`로 전송합니다.

```json
{
  "confirmed_value": null
}
```
- `null`은 요청 필드 생략이나 미확인 상태가 아닙니다.
- `MEDICATION_STRENGTH`, `DOSE_UNIT`, `TIMING`에만 `null`을 허용합니다.
- 이 경우 OCR `raw_value`는 이력으로 유지합니다.
- 응답은 `confirmed_value=null`, `confirmation_status=CONFIRMED`입니다.
- 필수 필드에 `null`을 전송하면 `422 VALIDATION_FAILED`를 반환합니다.

### 주요 오류

| 상태 | `code` | 설명 |
| ---: | --- | --- |
| `404` | `EXTRACTED_FIELD_NOT_FOUND` | 필드가 없거나 사용자가 접근할 수 없습니다. |
| `409` | `PRESCRIPTION_ALREADY_CONFIRMED` | 해당 문서의 처방이 이미 확정되어 필드를 수정할 수 없습니다. |
| `409` | `CONCURRENT_UPDATE_IN_PROGRESS` | 같은 문서의 처방 확정 또는 다른 수정이 처리 중입니다. 재시도할 수 있습니다. |
| `422` | `VALIDATION_FAILED` | 필수 필드에 `null` 또는 유효하지 않은 값을 전달했습니다. |

PATCH와 처방 확정은 대상 문서 row를 잠가 직렬화합니다. 두 `409`는 의미가 다르므로 클라이언트는 `code`로 분기합니다.
전체 공개 오류 코드의 재시도 가능 여부는 [공통 오류 응답 계약](./contracts/current/backend-error-response.md)의 「재시도 가능 여부」 절을 따릅니다.

- `PRESCRIPTION_ALREADY_CONFIRMED`: 이미 확정된 terminal 상태입니다. 편집을 종료하고 비편집 확정 화면으로 전환합니다.
- `CONCURRENT_UPDATE_IN_PROGRESS`: 잠금 경합에 의한 일시적 충돌입니다. 재시도하면 성공할 수 있으므로 편집 상태를 유지하고 확정 화면으로 전환하지 않습니다.

잠금 대기 상한은 3초이므로 이 응답은 요청 후 약 3초 뒤에 반환될 수 있습니다. 거부된 요청은 기존 `confirmed_value`를 변경하지 않습니다.

## OCR 수동 약물 추가

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/ocr-jobs/{job_id}/manual-medications` | `201 Created` | OCR 검수 결과에 사용자가 약물 1개를 수동 추가합니다. |

### 요청

Header:

| 이름 | 필수 | 규칙 |
| --- | --- | --- |
| `Idempotency-Key` | 예 | 16~255자의 ASCII 영숫자와 `-._:`만 허용 |

같은 `Idempotency-Key`와 같은 요청 body로 다시 요청하면 새 약물을 만들지 않고 최초 성공 응답을 재현합니다. 같은 key로 다른 body를 보내면 `409 IDEMPOTENCY_KEY_CONFLICT`를 반환합니다.

```json
{
  "medication_name": "직접입력약정",
  "medication_strength": "50mg",
  "dose_value": "0.5",
  "dose_unit": "정",
  "frequency_per_day": "2",
  "timing": "저녁 식후",
  "duration_days": "5"
}
```

- 사용자는 자신이 소유한 OCR Job에만 수동 약물을 추가할 수 있습니다.
- OCR Job이 `COMPLETED`인 경우에만 추가할 수 있습니다.
- 처방 확정 전까지만 추가할 수 있습니다. 처방 확정 이후에는 OCR 검수값과 확정 처방의 불일치를 막기 위해 거부합니다.
- 수동 입력값은 OCR 원문이나 자동 정규화 결과가 아니므로 `raw_value`, `normalized_value`, `confidence_score`는 `null`로 저장합니다.
- `normalization_version="manual-entry@1"`은 정규화 수행 결과가 아니라 사용자 수동 입력 필드임을 구분하는 표식입니다.
- 수동 입력값은 사용자 확정값이므로 `confirmed_value`에 저장하고 `confirmation_status=CONFIRMED`로 응답합니다.
- 생성되는 field 집합은 `MEDICATION_NAME`, `MEDICATION_STRENGTH`, `DOSE_VALUE`, `DOSE_UNIT`, `FREQUENCY_PER_DAY`, `TIMING`, `DURATION_DAYS`입니다.
- `MEDICATION_NAME`, `DOSE_VALUE`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`는 필수입니다.
- `MEDICATION_STRENGTH`, `DOSE_UNIT`, `TIMING`은 선택값이며 없으면 `null`로 저장할 수 있습니다.
- `DOSE_VALUE`는 `NUMERIC(10,3)` 범위의 양수, `FREQUENCY_PER_DAY`와 `DURATION_DAYS`는 `INTEGER(32비트)` 범위의 양수 정수여야 합니다.

### 응답

성공 응답은 `OcrJobResponse`입니다. 응답에는 기존 OCR 추출 필드와 새로 추가된 수동 약물 필드가 함께 포함됩니다.

수동 약물 필드 예시는 다음과 같습니다.

```json
{
  "field_type": "MEDICATION_NAME",
  "medication_index": 2,
  "raw_value": null,
  "normalized_value": null,
  "confirmed_value": "직접입력약정",
  "confidence_score": null,
  "confirmation_status": "CONFIRMED",
  "normalization_version": "manual-entry@1"
}
```

수동 추가된 약물은 이후 `POST /api/v1/documents/{document_id}/prescription` 처방 확정 시 기존 OCR 검수 필드와 같은 방식으로 확정 처방에 포함됩니다.

### 주요 오류

| 상태 | `code` | 설명 |
| ---: | --- | --- |
| `400` | `IDEMPOTENCY_KEY_REQUIRED` | `Idempotency-Key` header가 없거나 빈 값입니다. |
| `400` | `IDEMPOTENCY_KEY_INVALID` | `Idempotency-Key`가 길이 또는 허용 문자 규칙을 만족하지 않습니다. |
| `404` | `OCR_JOB_NOT_FOUND` | OCR Job이 없거나 사용자가 접근할 수 없습니다. |
| `404` | `MEDICAL_DOCUMENT_NOT_FOUND` | 연결된 의료문서가 없거나 사용자가 접근할 수 없습니다. |
| `409` | `OCR_JOB_NOT_COMPLETED` | OCR Job이 아직 완료되지 않아 수동 약물을 추가할 수 없습니다. |
| `409` | `PRESCRIPTION_ALREADY_CONFIRMED` | 해당 문서의 처방이 이미 확정되어 약물을 추가할 수 없습니다. |
| `409` | `CONCURRENT_UPDATE_IN_PROGRESS` | 같은 문서의 OCR 접수, 검수, 처방 확정 또는 다른 수정 요청이 처리 중입니다. 재시도할 수 있습니다. |
| `409` | `IDEMPOTENCY_KEY_CONFLICT` | 같은 `Idempotency-Key`로 이전과 다른 요청 body가 접수되었습니다. |
| `422` | `VALIDATION_FAILED` | 필수값이 비어 있거나 숫자·길이 제한을 만족하지 않습니다. |

## 처방 정보 확정

PR #429 / #398 변경: 동일 문서의 성공 재시도는 보존기간 내 저장된 최초 201을 재현한다. 정정 `PATCH /api/v1/prescriptions/{prescription_id}`도 같은 기준 버전·revision·내용이면 최초 200을 재현하고, 같은 기준의 다른 내용은 409 `IDEMPOTENCY_KEY_CONFLICT`다. 요청 형식은 유지한다. 소유권은 매번 확인하며 최신 상태는 GET으로 확인한다. 보존기간·도입 이전 자료·원자성은 [PD-398 구현 계약](contracts/proposed/python-prescription-integrity-398.md#확정정정-요청-멱등성-pd-398-r1)을 따른다.

### Endpoint

| Method | Path | 성공 상태 | 동작 |
| --- | --- | ---: | --- |
| `POST` | `/api/v1/documents/{document_id}/prescription` | `201 Created` | 문서의 최신 완료 OCR 결과 중 사용자가 검수한 필드로 처방 정보를 확정합니다. |

### 요청

- MVP에서는 별도 요청 본문 없이 `document_id`를 기준으로 처리합니다.
- Backend는 문서 소유권과 최신 OCR 작업의 `COMPLETED` 상태를 확인합니다.
- OCR 필드는 사용자가 확인한 `confirmed_value`만 처방 확정에 사용합니다.
- OCR `raw_value`, 처방 원문, Provider 원문 오류는 처방 확정 오류 응답의 `message`나 `details[].rejected_value`에 넣지 않습니다.
- `PRESCRIBED_DATE`, `MEDICATION_NAME`, `DOSE_VALUE`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`는 필수입니다.
- `MEDICATION_STRENGTH`, `DOSE_UNIT`, `TIMING`은 현재 MVP에서 선택값입니다.
- `MEDICATION_STRENGTH`는 최대 100자이며 확정 시 `medication.strength_text`로 저장합니다.
- `PRESCRIBED_DATE`는 `date.fromisoformat()`이 허용하는 ISO 8601 날짜 형식(예: `YYYY-MM-DD`, 하이픈 없는 `YYYYMMDD`, ISO week-date `YYYY-Www-D`), `MEDICATION_NAME`은 `VARCHAR(255)`, `DOSE_VALUE`는 `NUMERIC(10,3)`, `FREQUENCY_PER_DAY`와 `DURATION_DAYS`는 `INTEGER(32비트)` 범위에 맞게 Backend에서 사전 검증합니다.
- `DOSE_UNIT`은 `VARCHAR(50)`, `TIMING`은 `VARCHAR(255)` 길이를 초과하면 저장 전에 `422 VALIDATION_FAILED`로 거부합니다.
- 처방 확정 요청 body에서 검수 대상 OCR Job을 명시적으로 지정하는 `job_id` 연결은 Post-MVP 범위입니다.
- 값이 없는 선택 필드는 검수 화면에 빈 입력란으로 표시될 수 있으며, 저장하지 않아도 처방 확정을 차단하지 않습니다.
- 선택 필드에 OCR 값이 있거나 사용자가 직접 값을 입력한 경우에는 `confirmed_value`로 저장해야 처방을 확정할 수 있습니다.

### 주요 오류

| 상태 | `code` | 설명 |
| ---: | --- | --- |
| `404` | `MEDICAL_DOCUMENT_NOT_FOUND` | 사용자가 접근할 수 없는 문서입니다. |
| `409` | `OCR_JOB_NOT_COMPLETED` | OCR 처리가 완료되지 않았습니다. |
| `409` | `CONCURRENT_UPDATE_IN_PROGRESS` | 같은 문서의 extracted-field 수정 또는 다른 확정 요청이 처리 중입니다. 재시도할 수 있습니다. |
| `422` | `PRESCRIPTION_REQUIRED_FIELD_MISSING` | 처방 확정 필수 항목(`PRESCRIBED_DATE` 포함)이 누락되었습니다. |
| `422` | `VALIDATION_FAILED` | 필드 값의 형식이 올바르지 않습니다(`PRESCRIBED_DATE` 형식 오류 포함). |


처방 확정과 extracted-field PATCH는 대상 문서 row를 잠가 직렬화합니다. 잠금 획득 이후에 읽은 검수값만 확정에 사용하므로 확정 직전 commit된 PATCH가 확정 결과에 누락되지 않습니다. 잠금 대기가 3초를 초과하면 `409 CONCURRENT_UPDATE_IN_PROGRESS`를 반환하고 어떤 값도 변경하지 않습니다.

## 변경 이력

API 계약이 변경되면 관련 Issue와 Pull Request를 기록합니다.

| 날짜 | 관련 Issue/PR | 변경 내용 |
| --- | --- | --- |
| 2026-09-09 | Issue #374 | OCR 검수 결과에 약물 1개를 수동 추가하는 API를 반영 |
| 2026-09-01 | PR #107 후속 | 기본 404/405 공통 오류 형식, `/api/v1/*` 성공·오류 응답 `Cache-Control: no-store`, CORS preflight 제외 범위와 처방 OCR 원문 비노출 정책을 반영 |
| 2026-09-01 | Issue #101 | 처방 확정·extracted-field PATCH 직렬화와 신규 `409 CONCURRENT_UPDATE_IN_PROGRESS` 공개 오류 코드를 반영 |
| 2026-08-27 | Issue #94 / PR #96 | OCR LLM 구조화 metadata, 제품 함량 필드, 확정 후 extracted-field PATCH 409 차단 계약을 반영 |
| 2026-08-27 | Issue #91 | Approved v4의 OCR 비-RAG LLM→사용자 처방 확정→MFDS Candidate·Identification·Preflight와 Track F OTC Chat 경계를 목표 API에 반영 |
| 2026-08-24 | Issue #68 | 현재 동기 API와 Post-MVP-1 목표 비동기 API를 분리해 문서화 |
| 2026-08-24 | Issue #59 / PR #65 | 회원가입 MVP 입력값, OCR 실패 `error_message`, 처방 확정 필수값·DB 경계값 검증, OCR 최신 작업 정렬 기준을 반영 |
| 2026-08-21 | Issue #51 / PR #52 | OCR 결과 조회 응답에 `normalized_value`와 `normalization_version`을 추가하고, `raw_value`, `normalized_value`, `confirmed_value`의 역할을 명시 |

## #418 UNCONFIRMED backlog API (등록 구현 병합 완료)

`GET /api/v1/medication-checkins/unconfirmed`는 #462에서 실제 v1 앱에 등록·병합됐다. Bearer 인증과
SELF parent chain을 사용하고, `limit` 1..100(기본 20) 및 선택 UUID `cursor`로
UNCONFIRMED를 예정 시각·Check-in ID 오름차순 조회한다. 과거 version 기록도 포함한다.
보완은 기존 #202 Check-in PUT을 재사용하며, 성공 후 목록에서 제외되고 #456 날짜별 조회에는
수정된 Check-in revision·status가 반환된다. 보완된 cursor로 다음 페이지를 이어 조회할 수 있다.
Cursor 404에서는 cursor를 생략해 첫 페이지부터 재조회한다.

#426 승인은 미등록 후보에 한정된다. #462는 남한솔 APPROVED와 최종 HEAD CI 7/7 성공 후
2026-09-13 병합됐다. [PD-418](./governance/decisions/2026-09-10-unconfirmed-backlog-418.md)에
승인 범위와 commit 근거를 기록했다. [계약 문서](./contracts/proposed/unconfirmed-backlog-v1.md)는
Proposed 경로를 유지하며 Current 승격은 저장소 절차에 따라 별도 검토한다.
이 변경은 #138 Frontend 소비 검증이나 Production 공개 승인을 대신하지 않는다.

## #203 앱 내부 알림 — develop 반영 완료

PD-203의 [현재 Notification 계약](contracts/current/track-b-notifications-v1.md)을 구현한다. #430의 Backend 책임 리뷰·Frontend 소비 리뷰와 병합, #202/#474 인수를 근거로 Current에 반영됐다.

| Method | Path | 성공 | 동작 |
| --- | --- | --- | --- |
| GET | /api/v1/notifications?limit=20&offset=0 | 200 | 자신의 DELIVERED 목록, scheduled_at DESC·id DESC, items·next_offset |
| PATCH | /api/v1/notifications/{notification_id}/read | 200 | body {}, 최초 read_at 유지, notification.read |
| POST | /api/v1/medication-occurrences/{occurrence_id}/reminders | 201 | body {scheduled_at}, 확인 기한 전 PENDING occurrence의 사용자 요청 1회, medication-reminder.create |

쓰기에는 기존 Idempotency-Key 형식(16~255 ASCII 허용 문자)과 암호화 동기 snapshot이 적용된다. 성공은 data envelope, 오류는 공통 형식, 전체 응답은 no-store다. 알림 read/목록의 occurrence_local_date는 원본 occurrence 날짜이며 재알림 시각에서 추정하지 않는다. Track C REMINDER_SETUP은 기존 일정 PUT 흐름을 사용하며 위 재알림 POST를 호출하지 않는다. #202/#474 원래 약 조회와 Frontend 통합 검증이 완료됐다.


## #202 일정 API 연결 — 구현 PR 리뷰 대상

[일정 HTTP 계약](./contracts/proposed/track-b-schedule-api-v1.md)에 따라 다음 경로를 실제
v1 앱에 등록한다. PD-417의 승인된 의미와 #438 저장 서비스·#430 동일 session 알림
취소를 연결한 작업 브랜치 구현이며, HTTP 구체화의 지정 리뷰어 승인은 별도다.

- GET `/api/v1/medication-occurrences?date=YYYY-MM-DD`: SELF 최신 처방 한 건의 약별 일정 상태와 원래 KST 날짜의 occurrence/현재 Check-in. #628 구현 리뷰안은 latest와 같은 `created_at DESC, id DESC` 선택을 적용하고 과거 occurrence를 보존한다.
  각 `schedule_items[]`는 nullable `schedule`에 저장된 현재 일정 snapshot(시작일, 종료 방식·종료일, 복용 시각, 상태·revision)을 포함하며, 일정이 없으면 null이다. 수정 화면은 READY snapshot을 그대로 초기값으로 사용한다.
- PUT `/api/v1/prescription-version-medications/{prescription_version_medication_id}/schedule`: 명시적 설정·재활성화.
- PATCH 같은 경로: CANCELLED 요청과 반복 취소의 성공 snapshot.

요청·응답·오류 requiredness는 계약과 실제 OpenAPI를 따른다. #418 backlog 라우터 등록과
Check-in history route는 포함하지 않는다. [검증 기록](./validation/track-b/issue-202-schedule-api.md).

## #193 Safety → Barrier API — 구현 PR 리뷰 대상

Barrier의 expected_revision 불일치는 `409 BARRIER_RESPONSE_REVISION_CONFLICT`다.
Check-in 상태·revision 불일치의 `409 CHECKIN_FLOW_STALE`과 구분한다 (PD-193 revision 2).

요청·응답 및 구체화 delta 정본은 [제안 계약](./contracts/proposed/track-c-safety-barrier-api-193.md)이다.

Track C의 첫 두 쓰기 경로를 실제 v1 Router에 연결한다.

| Method | Path | 성공 | operationId |
| --- | --- | ---: | --- |
| POST | `/api/v1/safety-assessments` | 200 | `safety-assessment.create` |
| PUT | `/api/v1/medication-checkins/{checkin_id}/barrier-response` | 200 | `barrier-response.put` |

두 경로는 16~255자 `Idempotency-Key`, SELF 소유권 확인과 `no-store`를 적용하고 성공은
`data` envelope로 반환한다. Safety는 현재 `NOT_TAKEN` Check-in revision에서만 append-only로
저장하며, Barrier는 같은 revision의 최신 Safety가 `ROUTINE`일 때만 append-only로 저장한다.
`ANSWERED`는 `barrier_code`가 필요하고 `DECLINED`는 null이어야 한다. 동일 키·동일 요청은
최초 snapshot을 재현하고 동일 키·다른 요청은 `IDEMPOTENCY_KEY_CONFLICT`다.

승인 symptom code 판정표와 사용자 문구 version은 아직 연결되지 않았다. 기본 foundation은
빈 `symptom_codes=[]`만 `ROUTINE/NORMAL`, 비어 있지 않은 목록은 `UNKNOWN/UNKNOWN_RISK`로
fail-closed 처리한다. 따라서 이 API 등록은 `PUBLIC_TRACK_C` 공개 승인이나 의료 Safety
정책 완료를 뜻하지 않는다. [검증 기록](./testing/track-c-flow-193.md).

## #469 Web Push 구현 PR 검토 범위

`GET /api/v1/push/config`, `PUT /api/v1/push/subscriptions`,
`DELETE /api/v1/push/subscriptions/{subscription_id}`를 추가한다. 인증·SELF 소유권·
`no-store`, DTO/오류/계정 전환과 전송 정책은 [정규 계약](contracts/proposed/web-push-v1.md)에
기록한다. Proposed 상태로 책임 리뷰 대기이며 Production 등록·전송은 차단한다.
Notification의 앱 내부 게시·읽음 API 의미는 유지한다.
## #419 공통 복약 리포트 — Current

`GET /api/v1/medication-reports?period_days=7&end_date=2026-09-13`
(`operationId=medication-reports.get`)는 기본 리포트와 진료 보기가 함께 사용하는 SELF 집계다.
`period_days`는 필수 7/30, `end_date`는 선택이며 기본값은 요청 시각의 KST 오늘이다.
종료일을 포함한 7/30일을 원래 `scheduled_local_date`로 조회하며 현재·과거 처방 version을 포함한다.

성공은 `200 {data: ...}`다. 상태별 횟수, 두 비율의 분자·분모·백분율, 원래 날짜별
occurrence와 현재 Check-in·정정 여부·갱신 시각, 사용자 표시용 `medication_name`,
nullable `strength_text`, 서버 산정 `time_slot`을 반환한다. 복용률은
`TAKEN/(TAKEN+NOT_TAKEN)`, 기록 확인률은
`(TAKEN+NOT_TAKEN)/(TAKEN+NOT_TAKEN+UNCONFIRMED)`다.
백분율은 소수 첫째 자리 ROUND_HALF_UP이며 분모 0은 null이다.
PENDING·CANCELLED는 두 비율에서 제외한다. 조회에서 Check-in을 생성하지 않고
기한이 지난 PENDING 수를 `overdue_pending_count`로 따로 표시한다.

미인증은 기존 401, 잘못된 기간·미래 종료일·날짜 계산 underflow는 `422 VALIDATION_FAILED`다.
빈 SELF 조회는 `200`과 빈 records·0 count·null 비율이다. 공통 오류·no-store를 유지한다.
`time_slot`은 `scheduled_at`을 Asia/Seoul 기준으로 변환해 `BREAKFAST`(05:00-10:59),
`LUNCH`(11:00-14:59), `DINNER`(15:00-20:59), `BEDTIME`(21:00-04:59) 중 하나로
Backend가 산정한다. Frontend는 내부 ID를 표시명으로 노출하거나 `scheduled_at`으로
아침·점심·저녁 슬롯을 자체 재분류하지 않는다. 리포트 전용 DTO를 추가했으며 기존
일정·Check-in 응답, DB schema와 쓰기 경계는 바꾸지 않는다.

정본은 [리포트 v1 Current 계약](contracts/current/medication-report-v1.md),
검증과 Frontend fixture는 [#419 검증 기록](validation/track-b/issue-419-medication-report.md)을 따른다.
Backend #478과 Frontend #574가 develop에 병합됐으며 Production 공개 승인은 별도다.

### #202 occurrence 원래 약 표시 조회 — develop 반영 완료

`GET /api/v1/medication-occurrences/{occurrence_id}/medication`은 SELF 소유 occurrence의
원래 prescription version medication에서 약명·제품 함량·1회 복용량/단위를 읽습니다.
현재 version으로 대체하지 않으며 비활성 version·취소 occurrence의 보존 기록도 조회합니다.
조회로 알림 읽음·Check-in·Audit을 생성하거나 수정하지 않습니다.

200 `data`는 occurrence_id, prescription_version_id, prescription_version_medication_id,
medication_name, strength_text, dose_value, dose_unit입니다. 모든 키가 존재하고 마지막 세 값은
nullable입니다. 없는/타인 occurrence는 동일 404 MEDICATION_OCCURRENCE_NOT_FOUND,
무인증 401, UUID 형식 오류 422 및 기존 no-store·trace 정책을 적용합니다.

[현재 계약·Decision](contracts/current/track-b-occurrence-medication-v1.md)은 #474 Backend 승인·병합과 #202 Frontend 인수 승인을 근거로 Current입니다.
[실제 합성 응답과 검증](validation/track-b/issue-202-closure-readiness.md)을 함께 확인합니다.

## #556 생활 시간 저장·조회 API — 구현 브랜치 검토 대상

인증 사용자의 SELF profile을 대상으로 `GET /api/v1/lifestyle-times`와
`PUT /api/v1/lifestyle-times`를 제공한다. 사용자나 profile 식별자를 요청으로 받지 않는다.

- GET 미저장은 `revision=0`, `updated_at=null`, `timezone="Asia/Seoul"`, `days=[]`를 반환한다.
- PUT body의 `expected_revision`과 `days`는 필수이며 생략한 요일까지 초기화하는 전체 교체다.
- PUT에는 기존 형식의 `Idempotency-Key`가 필수다. 성공마다 revision이 증가하고 같은 key·같은
  정규 요청 replay는 최초 200 snapshot을 반환해 증가하지 않는다.
- stale revision은 `409 LIFESTYLE_TIMES_REVISION_CONFLICT`, SELF profile 확인 실패는
  `404 LIFESTYLE_TIMES_NOT_FOUND`다. 공통 401·422와 멱등성 400·409·503 오류를 유지한다.
- 모든 응답은 `Cache-Control: no-store`이며 입력 원문을 오류 details나 로그에 넣지 않는다.

요일·식사 상태·행동 종류·자정 구간의 정확한 DTO와 상한은
[Proposed 계약](contracts/proposed/track-b-lifestyle-times-v1.md), 합성 요청·응답은
[#556 검증 기록](validation/track-b/issue-556-lifestyle-times.md)을 따른다. 저장 자체는 처방,
일정, occurrence, 알림 또는 Check-in을 변경하지 않고 추천·의료 규칙을 실행하지 않는다.

### Track C Plan 목록·조회·완료·취소 (#867 목록 / #617 lifecycle)

`GET /api/v1/support-action-plans`는 SELF 소유 Plan 목록을 최신 생성순으로 반환한다. 저장된 계획을 앱 재진입 뒤 다시 찾기 위한 읽기 전용 경로이며, 브라우저 저장소에 건강정보를 보관하지 않는다. `GET /api/v1/support-action-plans/{id}`는 SELF 소유 Plan의 저장 이력을 반환한다. `PATCH`는
`status=COMPLETED|CANCELLED`, strict `confirmed=true`와 Idempotency-Key로 ACTIVE의 단일 종료를 기록한다.
목록 응답은 `SupportActionPlanListResponse`, 상세 응답은 기존 `SupportActionPlanResponse`다. 목록은 plan id·support code·status·timestamp만 담고 상세 snapshot은 `{id}` 조회에서만 반환한다. 완료는 최신 Safety·Barrier를 재검증하며, 종료 상태의 새 요청은
409 ACTION_PLAN_STATE_CONFLICT다. 목록 조회의 SELF 소유권·정렬·얇은 DTO는 [목록 계약](contracts/current/track-c-plan-list-867.md)을 따르고, 상세 오류·잠금·재전송은 [lifecycle 계약](contracts/current/track-c-plan-lifecycle-617.md)을 따른다.
목록 API는 #867/PR #873의 새 Decision·Contract Freeze로 분리한다. 단건 조회와 완료·취소 lifecycle은 권가빈 구현·김지혜 승인 후 PR #618이 `a542bcc2`로 병합된 #617 계약을 따른다. Frontend 목록 화면·메뉴 진입점과 외부 공개 승인은 별도다.

### Track C 완료 계획 Follow-up (#194 후속 / PR #631 구현)

`GET /api/v1/support-action-plans/{id}/followups`는 SELF 소유 Plan의 현재 평가 또는 `data=null`을 반환한다.
`POST`는 `response=HELPED|NOT_HELPED|NOT_SURE`, strict integer `expected_revision>=0`과 Idempotency-Key를 받는다.
COMPLETED 계획에만 최초 제출(기대 revision 0)·정정(현재 평가 revision)을 허용하며 최초 1, 정정 +1을 기록한다.
완료 뒤 Check-in·Safety·Barrier가 바뀌어도 과거 평가를 제출·정정할 수 있다. 최초 성공 snapshot replay와
현재값 GET을 구분하며 평가·정정 audit·암호화 snapshot은 원자적이다. Plan 상태·복약 기록은 변경하지 않는다.
성공은 200이며 `data`는 followup_id, support_action_plan_id, response, revision, created_at, updated_at이다.
나중에는 요청하지 않는다. SELF 404, 상태/revision/멱등 409, no-store와 상세 오류는
[Current 계약](contracts/current/track-c-followup-api-194.md)을 따른다. 권가빈 구현·김지혜 책임 리뷰로 같은 PR에서
상태를 정렬한다. 최종 승인·병합 대기이며 병합 전 develop의 동작이나 Frontend 인수·외부 공개 완료를 뜻하지 않는다.
`ACTION_PLAN_STATE_CONFLICT`는 작업의 Plan 상태 전제조건 불충족을 뜻하는 공용 code다.
Plan PATCH는 ACTIVE가 아니면, Follow-up POST는 COMPLETED가 아니면 반환하므로 호출한 endpoint별로 복구한다.

### Track C 일정 변경·외출 상황 선택 (#194 구현·리뷰 대상)

Support GET query와 Plan 생성 body의 선택적 `travel_situation`은 SCHEDULE_CHANGED 또는
MEDICATION_NOT_WITH_ME다. 일정 변경·외출에만 허용하고 각각 일정 확인·약 챙기기 계획을 제안한다.
생략은 기존 단일 제안을 유지한다. 입력 조건·422·Plan 재검증·멱등성은
[Current 계약](contracts/current/track-c-travel-situation-194.md)을 따른다. 최종 승인·병합 전이다.

`GET /api/v1/support-action-plans/{id}/resources`는 SELF 소유 계획의 원래 사유·복약 기록 ID/날짜·약 항목 ID와
저장 당시 정적 안내를 반환한다. 과거 문구를 활성 문구로 대체하지 않는다.
[계획별 자료 계약](contracts/current/track-c-plan-resources-194.md)은 PR #639에서 Current로 정렬하며, 최종 리뷰·병합 대기다.
약별 Citation 또는 임상 Safety 정책의 구현 완료가 아니다.

## #633 Guide·Chat 피드백 — Local 구현 병합, Proposed 계약 정렬

[계약](contracts/proposed/guide-chat-feedback-v1.md)과 [PD-633](governance/decisions/2026-09-16-guide-chat-feedback-633.md)을 따른다.
`POST /api/v1/guides/{guide_id}/feedback`,
`POST /api/v1/chat-sessions/{session_id}/messages/{message_id}/feedback`은
`rating: POSITIVE | NEGATIVE`, 선택 `comment`를 받아 신규 201·재제출 200을 반환한다.
완료 Guide·ASSISTANT/COMPLETED Chat만 허용하며 부모 SELF 소유권을 검증한다.
같은 경로의 DELETE는 본인 target의 feedback을 제거하고 204를 반환한다. GET은 추가하지 않는다.
응답 data는 id·rating·created_at·updated_at이며 comment·의료 원문은 반환하지 않는다.
미완료/USER target은 409 FEEDBACK_TARGET_NOT_READY, 타인·없는 target은 404 NOT_FOUND다.
NUL·잘못된 Unicode·길이 초과·잘못된 rating은 공통 422다. 모든 응답에 no-store를 적용한다.
ENV=local 외에는 POST/DELETE 모두 404이며 실제 사용자 수집·Production 공개 승인은 별도다.

### #193 내부 합성 데모 — Proposed 구현 검토

`POST /safety-assessments`의 body·response shape는 그대로다. 기본 OFF인 Local 7일 데모를
명시적으로 켜면 지정 합성 계정의 구조화 증상을 EMERGENCY/URGENT/UNKNOWN으로 분기하며,
빈 목록은 기존 foundation과 같다. 데모 환경·기간·계정·artifact 실패는 새 mutation에
`503 SAFETY_DEMO_UNAVAILABLE`를 반환한다. 이미 성공한 멱등 요청은 최초 snapshot을 재현한다.
자세한 버전·입력 매핑은 [Proposed 계약](contracts/proposed/track-c-safety-barrier-api-193.md)을 따른다.
공개 승인·환자용 문구 승인·Frontend 증상 UI 연결을 의미하지 않는다.

## #670 명시적 처방 시간 후보 — Local 구현 검토안

POST `/api/v1/prescription-version-medications/{id}/schedule-recommendation`은 확정 처방 문구와
입력 식사 종료 시각으로 후보만 계산한다. 기존 일정 PUT의 선택 `recommendation_context`가 있으면
서버가 저장 시 재계산한다. `409 SCHEDULE_RECOMMENDATION_CONFLICT` 및 전체 DTO는
[Proposed 계약](contracts/proposed/track-b-explicit-schedule-recommendation-v1.md)을 따른다.
Backend non-local은 404, Frontend는 DEV 전용이며 공개 승인을 뜻하지 않는다.


#809 OCR 정규화 이미지의 API·DB 변경은 [정규화 이미지 계약](contracts/current/ocr-normalized-image.md)을 참조합니다.
