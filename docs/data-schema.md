# 데이터 구조 및 ERD

## 목적

테이블, 관계, 상태값과 주요 데이터 제약조건을 기록합니다.

## 현재 물리 DB 구성

현재 Backend의 물리 DB는 PostgreSQL 17입니다.

- SQLAlchemy 비동기 드라이버: `postgresql+asyncpg`
- Alembic 스키마 관리 대상: PostgreSQL
- Docker Compose 서비스명: `postgres`
- 애플리케이션 컨테이너 내부 포트: `5432`
- 로컬 공개 포트 기본값: `5432`

이번 전환은 물리 DB 엔진 교체이며 API 계약과 논리적 데이터 모델은 유지합니다.

UUID는 PostgreSQL native `UUID` 타입으로 변경하지 않고 기존 데이터 및 API 호환성을 위해 `CHAR(36)` 문자열로 저장합니다. Python 코드에서는 공통 `UUIDChar` 타입을 통해 `UUID` 객체와 DB 문자열 사이를 변환합니다. PostgreSQL native `UUID` 전환은 별도 migration 범위입니다.

`DateTime(timezone=True)` 필드는 PostgreSQL에서 시간대가 포함된 timestamp로 관리합니다. 애플리케이션의 컬럼별 UTC 또는 `Asia/Seoul` 시간대 정책은 기존 API·모델 계약과 동일하게 유지합니다.

물리 DB를 PostgreSQL로 전환하더라도 기본키, 외래키, Enum, 상태값과 nullable 의미 등 외부에서 관찰되는 논리적 계약은 변경하지 않습니다.

## 현재 구현 테이블

| 영역 | 테이블 | 현재 사용 상태 |
| --- | --- | --- |
| 사용자 | `user` | 인증·사용자 정보에 사용 |
| 회원탈퇴 | `account_deletion_request` | account-lifecycle-v1(#206) 4~5절: 회원탈퇴 요청 접수 transaction과 이후 삭제·보존 처리 감사 기준. 탈퇴 요청 접수 API는 구현, 삭제·보존 처리는 후속 PR 범위 |
| 사용자 동의 | `user_consent` | PD-207 목적별 최신 동의 상태 저장 기반. 사용자 동의 상태 API는 #510에서 구현. OCR 목적은 #505에서 Backend 동의 API·접수 Gate와 Worker 재검사에 연결; GUIDE/CHAT 목적은 동기 Provider 호출 전 Gate에 연결; NOTIFICATION 실행 Gate는 후속 범위 |
| 프로필 | `profile` | 본인 단일 `SELF` profile과 사용자 리소스 소유권 기준에 사용 |
| 의료문서 | `medical_document` | 처방전 metadata와 로컬 파일 object key 저장 |
| OCR | `ocr_job`, `extracted_field` | 동기 OCR 상태, 원문·정규화·사용자 확정값 저장 |
| 처방 | `prescription`, `medication` | 사용자 확정 처방과 약물 저장 |
| 가이드 | `guide` | 동기 생성 상태·본문·모델·프롬프트 버전 저장 |
| 채팅 | `chat_session`, `chat_message` | 세션과 USER·ASSISTANT 메시지, 생성 상태 저장 |
| 의료 지식 | `knowledge_document`, `knowledge_chunk`, `rag_knowledge_index`, `rag_knowledge_index_member`, `retrieval_run`, `retrieval_signal`, `retrieval_hit` | #178 Knowledge Evidence Index 저장 기반 및 PostgreSQL Evidence Search + 결정적 RRF + Retrieval Run persistence 구현 브랜치. revision `178b1c2d3e4f`에서 lexical GIN 인덱스 추가, `178c2d3e4f50`에서 retrieval run/signal/hit 테이블 추가. Reranker·actual evaluation·공개 활성화는 후속 범위 |
| 인용 | `guide_citation`, `chat_citation` | Schema-only Post-MVP 골격, 현재 생성·API 경로에서 미사용 |
| 비동기 실행 | `ai_job`, `outbox_event`, `idempotency_record` | `JobIntakeService`(#147)의 Job 접수 transaction과 DB Outbox 선점·`WorkerMessage` 조립·Redis 발행·fencing 완료(#219)가 repository·service 계층에 연결됨. 실제 OCR·Guide·Chat API DTO·응답 경로는 아직 미연결(#148) |
| 비동기 실행(schema-only) | `ai_job_attempt`, `message_quarantine`, `dlq_outbox_event` | Schema-only Post-MVP 골격, 현재 repository·service·API 경로에서 미사용 |
| RAG Source·Catalog | `rag_source`, `rag_source_endpoint`, `rag_source_operation`, `rag_source_snapshot`, `rag_source_snapshot_member`, `rag_source_ingestion_run`, `rag_source_ingestion_artifact`, `rag_source_snapshot_verification`, `rag_entity_identity`, `rag_medication_product`, `rag_medication_ingredient`, `rag_medication_alias`, `rag_medication_product_component`, `rag_medication_search_entry`, `rag_catalog_set`, `rag_catalog_set_source`, `rag_catalog_set_member`, `rag_catalog_set_hash` | #164·#165 기반과 #166 안정 Identity·Catalog 구성원·불변 v2 Set/manifest, #178 선행 Snapshot member 저장 기반. D-02 실행 provenance와 Runtime 활성화는 후속 범위 |
| RAG Source Use Approval | `rag_source_use_approval` | #807 Source Snapshot별 canonical environment·Source Use Purpose·explicit `approval_version`에 대한 historical approval facts. `PATIENT_CITATION`은 Catalog 승인·Bundle membership·Snapshot CURRENT·Citation Member Decision과 별도이며 migration `807a1b2c3d4e`로 저장 기반을 추가한다. |
| RAG Runtime Bundle Citation Pin | `rag_runtime_bundle_citation_approval` | #853 Runtime Bundle canonical content가 소비할 exact historical #807 `PATIENT_CITATION` approval을 전용 child row로 pin한다. migration `853a1b2c3d4e`, manifest projection v2, Worker exact-pair read를 사용하며 NEW C 판단은 포함하지 않는다. |
| RAG Candidate Index | `rag_candidate_index_version`, `rag_candidate_index_member` | #168(RAG-07B) RAG-07A(#167) build 결과의 영속·멱등 build transaction. #583은 `BUILDING → READY/FAILED`와 기존 READY `RETIRED` 전이를 repository transaction으로 추가 |

본인 단일 `SELF` profile과 `profile_id` 기반 소유권 전환은 #117 구현 PR에서 도입했습니다. 보호자·멀티 프로필·위임 권한은 후속 범위이며, 현재 구현은 사용자 1명당 `SELF` profile 1개만 허용합니다. 복약 일정·occurrence와 Check-in 저장·정정 경계는 아래 분할 구현 상태를 따르며, B4 공개 API와 Track C 상세 구현은 아직 목표 계약이다.

## 변경 원칙

DB 모델 또는 마이그레이션 변경 시 이 문서와 API 영향을 함께 갱신합니다.

## 사용자

`user` 테이블은 MVP 인증과 내 정보 조회에 사용합니다.

| 컬럼 | 타입 | Nullable | 설명                                                                         |
|---|---|---:|------------------------------------------------------------------------------|
| `email` | `VARCHAR(40)` | No | 소문자로 정규화해 저장하는 로그인 이메일. 저장된 소문자 값을 기준으로 unique |
| `hashed_password` | `VARCHAR(128)` | No | 해시된 비밀번호                                                              |
| `name` | `VARCHAR(20)` | No | 사용자 이름                                                                  |
| `gender` | `ENUM('MALE', 'FEMALE')` | Yes | Post-MVP 추가 정보 입력 대상                                                 |
| `birthday` | `DATE` | Yes | Post-MVP 추가 정보 입력 대상                                                 |
| `phone_number` | `VARCHAR(20)` | Yes | Post-MVP 추가 정보 입력 대상. unique                                         |
| `is_active` | `BOOLEAN` | No | 로그인 가능 여부. `account_status`가 `ACTIVE`가 아니면 함께 `false` |
| `account_status` | `VARCHAR(25)` | No | 계정 상태. `ACTIVE`, `WITHDRAWAL_REQUESTED`, `WITHDRAWN` |
| `withdrawal_requested_at` | timezone datetime | Yes | 회원탈퇴 요청 시각 |
| `withdrawn_at` | timezone datetime | Yes | 회원탈퇴 완료 시각 |
| `token_version` | `INTEGER` | No | 로그아웃·비밀번호 재설정·회원탈퇴 시 증가하는 세션 무효화 카운터. 기본값 `0` |

MVP 회원가입 요청은 `name`, `email`, `password`만 받습니다. 가입 직후 `gender`, `birthday`, `phone_number`는 `null`일 수 있습니다.

이메일은 회원가입, 로그인 및 내 정보 수정 시 Backend에서 소문자로 정규화합니다. DB에는 정규화된 값만 저장하며, 조회 API도 저장된 소문자 값을 반환합니다. 이메일 unique와 중복 판정 역시 정규화된 값을 기준으로 적용하므로 대소문자만 다른 이메일은 동일하게 취급합니다.

access token과 refresh token에는 발급 시점의 `token_version`을 포함합니다. 인증된 요청과 `GET /api/v1/auth/token/refresh`는 DB의 `user.token_version`, `account_status`, `is_active`를 다시 확인하며, 로그아웃은 `token_version`을 DB에서 원자적으로 `+1`하고 `refresh_token` 쿠키를 삭제합니다.

`refresh_session` 테이블은 refresh token rotation의 재사용 탐지를 로그인(세션) 단위로 관리합니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | Refresh Session PK. refresh token payload의 `session_id` 클레임과 같음 |
| `user_id` | `CHAR(36)` | No | `user.id` FK |
| `active_jti` | `VARCHAR(32)` | No | 이 세션에서 현재 유효한 refresh token의 jti |
| `created_at` | timezone datetime | No | 세션(로그인) 생성 시각 |
| `updated_at` | timezone datetime | No | 마지막 rotation 시각 |

`GET /api/v1/auth/token/refresh`는 매 호출마다 새 refresh token을 발급해 해당 `refresh_session.active_jti`를 교체합니다(rotation). 절대 만료는 로그인 시점 기준으로 고정되어 rotation으로 늘어나지 않습니다. 제출된 refresh token의 jti가 그 세션의 `active_jti`와 다르면(이미 rotation된 token 재사용) `token_version`을 즉시 `+1`해 전체 세션을 무효화합니다. `session_id`로 row를 스코프하므로 같은 사용자의 다른 기기 로그인(다른 `refresh_session` row)에는 영향을 주지 않습니다.

`password_reset_token` 테이블은 비밀번호 재설정 1회용 token을 관리합니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | Password Reset Token PK |
| `user_id` | `CHAR(36)` | No | `user.id` FK |
| `token_hash` | `VARCHAR(64)` | No | 원문 token의 SHA-256 해시. 원문은 저장하지 않음 |
| `created_at` | timezone datetime | No | 발급 시각 |
| `expires_at` | timezone datetime | No | 만료 시각(기본 발급 후 30분) |
| `used_at` | timezone datetime | Yes | 소비 시각. `NULL`이면 미사용 |

재설정 완료 시 같은 transaction에서 비밀번호 변경, 해당 사용자의 미사용·미만료 `password_reset_token` 전체 소비, `token_version + 1`을 함께 처리합니다. 만료된 행을 지우는 별도 정리 배치는 두지 않고(`idempotency_record`와 동일하게 lazy cleanup), 조회 시 `expires_at` 조건으로만 거릅니다.

`account_deletion_request` 테이블은 회원탈퇴 요청 이후 개인정보·건강정보 삭제·보존 처리의 감사 기준입니다(`docs/contracts/proposed/account-lifecycle-v1.md` 5절). 로그인 가능 여부는 `user.account_status`가 판단하고, 이 테이블은 삭제·보존 처리의 대기·진행·완료·실패 상태와 재처리 근거만 관리합니다. 탈퇴 요청 접수 API는 `ACCOUNT_WITHDRAWAL_REQUEST_ENABLED=true`에서만 성공 transaction으로 `PENDING` row를 생성합니다. 기본값은 `false`이며, 실제 삭제·보존 처리 로직은 후속 PR 범위입니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | Account Deletion Request PK |
| `user_id` | `CHAR(36)` | No | `user.id` FK |
| `status` | `VARCHAR(20)` | No | `PENDING`\|`IN_PROGRESS`\|`COMPLETED`\|`FAILED` |
| `requested_at` | timezone datetime | No | 탈퇴 요청 transaction이 커밋된 시각 |
| `started_at` | timezone datetime | Yes | 삭제·보존 처리 시작 시각 |
| `completed_at` | timezone datetime | Yes | 삭제·보존 처리 완료 시각 |
| `failed_at` | timezone datetime | Yes | 마지막 실패 시각 |
| `retry_count` | `INTEGER` | No | 내부 재시도 횟수. 기본값 `0` |
| `last_error_code` | `VARCHAR(100)` | Yes | 운영 확인용 내부 실패 사유. 원문 예외 메시지나 개인정보는 저장하지 않음 |
| `created_at` | timezone datetime | No | row 생성 시각 |
| `updated_at` | timezone datetime | No | 마지막 갱신 시각 |

한 사용자에게 terminal 전 상태(`PENDING`/`IN_PROGRESS`/`FAILED`)의 활성 요청이 동시에 여러 개 생기지 않도록 `user_id` 기준 partial unique index(`status IN ('PENDING', 'IN_PROGRESS', 'FAILED')`)를 둡니다. `COMPLETED`는 이 제약 대상이 아니라 과거 이력으로 여러 개 남을 수 있습니다.

`email_verification_token` 테이블은 회원가입 전 이메일 소유 확인용 1회성 token을 관리합니다. 별도 공개 이메일 중복 확인 API를 만들지 않으며, 최종 중복 방어는 기존 `POST /api/v1/auth/signup`의 `409 CONFLICT`가 담당합니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | Email Verification Token PK |
| `email` | `VARCHAR(40)` | No | 인증 대상 이메일. 아직 User row가 없을 수 있어 FK를 두지 않음 |
| `purpose` | `VARCHAR(30)` | No | 현재 `SIGNUP`만 허용 |
| `token_hash` | `VARCHAR(64)` | No | 원문 token의 SHA-256 해시. 원문은 저장하지 않음 |
| `created_at` | timezone datetime | No | 발급 시각 |
| `expires_at` | timezone datetime | No | 만료 시각(기본 발급 후 30분) |
| `verified_at` | timezone datetime | Yes | 인증 완료 시각. `NULL`이면 미인증 |

인증 요청은 같은 이메일·목적에 대해 `EMAIL_VERIFICATION_REQUEST_COOLDOWN_SECONDS`(기본 60초) 안에 새 token을 만들지 않습니다. 인증 완료 시 같은 이메일·목적의 미사용·미만료 token을 함께 인증 완료 처리해 이전 링크 재사용을 차단합니다.

이메일 발송은 `email_verification_token`이나 `password_reset_token` 테이블에 원문 token을 저장하지 않고 `EmailSender` adapter 경계에서만 원문을 사용합니다. 기본값 `EMAIL_PROVIDER=noop`은 발송하지 않으며, 이번 범위에서 SMTP adapter는 local 검증용으로만 사용할 수 있습니다. Production/Staging SMTP 활성화와 실제 Provider 계정·비용 정책은 후속 보안·배포 설정 PR에서 확정합니다.

`user_consent` 테이블은 PD-207의 목적별 최신 동의 상태 저장 기반입니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | User Consent PK |
| `user_id` | `CHAR(36)` | No | `user.id` FK. 동의 주체 |
| `purpose` | `VARCHAR(20)` | No | 동의 목적. `OCR`, `GUIDE`, `CHAT`, `NOTIFICATION` |
| `status` | `VARCHAR(20)` | No | 최신 동의 상태. `GRANTED`, `WITHDRAWN` |
| `policy_version` | `VARCHAR(100)` | No | 동의 또는 철회 판정에 사용한 목적별 policy version |
| `granted_at` | timezone datetime | Yes | `GRANTED` 전환 시각. `GRANTED` 상태에서는 필수 |
| `withdrawn_at` | timezone datetime | Yes | `WITHDRAWN` 전환 시각. `WITHDRAWN` 상태에서는 필수, `GRANTED` 상태에서는 `NULL` |
| `created_at` | timezone datetime | No | row 생성 시각 |
| `updated_at` | timezone datetime | No | 최신 상태 갱신 시각 |

DB 제약:

- `(user_id, purpose)` unique로 사용자별·목적별 current row를 하나로 제한
- `purpose IN ('OCR', 'GUIDE', 'CHAT', 'NOTIFICATION')`
- `status IN ('GRANTED', 'WITHDRAWN')`
- `policy_version`은 빈 문자열 금지
- `GRANTED`는 `granted_at` 필수 및 `withdrawn_at=NULL`, `WITHDRAWN`은 `withdrawn_at` 필수

row가 없으면 미동의로 판정한다. 이 테이블은 최신 상태만 저장하며 과거 동의 이력을 append-only audit으로 남길지는 후속 Decision 또는 계약 갱신 범위다. 사용자 동의 상태 API는 #510에서 이 최신 row를 조회·변경한다. OCR 목적은 #505에서 `GET/POST/DELETE /api/v1/users/me/consents/OCR`, Backend 접수 전·문서 잠금 후 검사, Worker의 CLOVA 전·LLM 전·결과 저장 전 재검사와 `CONSENT_REQUIRED`/OCR `CONSENT_WITHDRAWN` 차단 저장에 연결했다. GUIDE/CHAT 목적은 동기 Guide 생성 요청과 Chat 메시지 생성 요청에서 소유권 확인 후 Provider 호출·Guide/Message row 생성 전 각각 `purpose=GUIDE`/`purpose=CHAT` 최신 동의 row로 검사한다. `OCR_CONSENT_POLICY_VERSION`이 비어 있으면 fail-closed이며, 최종 안내 문구·policy version과 실제 사용자 대상 LLM 전송은 승인되지 않았다. NOTIFICATION 목적의 실행 Gate는 후속 범위다.

## PROFILE SELF 소유권

`profile` 테이블은 본인 단일 `SELF` profile을 저장합니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `id` | `CHAR(36)` | No | Profile PK |
| `user_id` | `CHAR(36)` | No | `user.id` FK |
| `profile_type` | `VARCHAR(30)` | No | 현재는 `SELF`만 허용 |
| `display_name` | `VARCHAR(100)` | No | 기본 표시명 |
| `created_at` | timezone datetime | No | 생성 시각 |
| `updated_at` | timezone datetime | No | 수정 시각 |

DB 제약:

- `(user_id, profile_type)` unique
- `profile_type = 'SELF'` CHECK

회원가입 경로는 사용자 생성과 함께 SELF profile을 생성합니다. 기존 사용자처럼 SELF profile이 없을 수 있는 row가 신규 의료문서를 생성할 때는 `INSERT ... ON CONFLICT DO NOTHING RETURNING` 기준으로 SELF profile을 멱등 생성한 뒤 같은 transaction에서 리소스 `profile_id`로 사용합니다.

## 사용자 리소스 소유권 관계

사용자 의료 리소스는 `profile_id`를 기준으로 소유권을 확인합니다. 소유권이 없거나 리소스가 존재하지 않으면 존재 여부를 숨기기 위해 동일하게 `404`를 반환합니다.

| 테이블 | 소유권 기준 |
| --- | --- |
| `medical_document` | `medical_document.profile_id` |
| `ocr_job` | `ocr_job → medical_document → profile_id` |
| `prescription` | `prescription.profile_id` |
| `guide` | `guide.profile_id` |
| `chat_session` | `chat_session.profile_id` |
| `chat_message` | `chat_message → chat_session → profile_id` |

부모·자식 리소스의 `profile_id`가 달라지는 상태는 DB 제약으로 차단합니다.

| 관계 | 제약 |
| --- | --- |
| `medical_document` | `(id, profile_id)` unique |
| `prescription` | `(id, profile_id)` unique, `(document_id, profile_id) → medical_document(id, profile_id)` composite FK |
| `guide` | `(prescription_id, profile_id) → prescription(id, profile_id)` composite FK |
| `chat_session` | `(prescription_id, profile_id) → prescription(id, profile_id)` composite FK, `prescription_id`·`prescription_version_id` nullable(비처방전 일반 세션, migration `928a1b2c3d4e`), `chk_chat_session_prescription_pair`로 두 컬럼의 동시 NULL 또는 동시 NOT NULL 보장 |

`ocr_job.profile_id`와 `chat_message.profile_id`는 직접 저장하지 않습니다. OCR 작업은 의료문서에 종속되고, Chat message는 세션에 종속되므로 부모 chain의 `profile_id`를 기준으로 확인합니다.

## OCR 작업

`ocr_job` 테이블은 OCR 처리 상태와 오류 정보를 저장합니다.

#458은 nullable `llm_processing VARCHAR(32)`와 일반 CHECK 제약
`chk_ocr_llm_processing`을 추가합니다. 허용 값은 `APPLIED`, `SKIPPED_MINIMIZATION`,
`NOT_REQUESTED`이며 null은 기존 기록의 미확인 상태입니다. 완료된 LLM 생략 작업도 OCR 검수
결과는 보존하며, 상태 판정과 외부 호출 차단은 애플리케이션 Service/Worker에서 수행합니다.
이 migration은 RLS나 DB Trigger를 만들지 않습니다. non-null 이력이 있으면 downgrade를
중단해 실행 근거를 우발적으로 제거하지 않습니다.

| 컬럼 | 타입           | Nullable | 설명 |
|---|----------------|---:|---|
| `created_sequence` | `BIGINT`       | No | 같은 `created_at` 안에서 최신 작업을 안정적으로 정렬하기 위한 생성 순서 기준 |
| `ai_job_id` | `CHAR(36)` | Yes | `ai_job.id` nullable FK. AI Job 삭제 시 `NULL`로 전환되며 하나의 AI Job은 최대 하나의 OCR 작업에만 연결 |
| `error_code` | `VARCHAR(100)` | Yes | 실패 상태의 안전한 오류 코드 |
| `error_message` | `VARCHAR(500)` | Yes | 실패 상태 조회 응답에 포함할 수 있는 안전한 사용자 안내 문구 |
| `engine_name` | `VARCHAR(100)` | Yes | 실제 OCR 실행 엔진 식별자 |
| `model_version` | `VARCHAR(100)` | Yes | OCR 구조화에 사용한 실제 모델 ID |
| `prompt_version` | `VARCHAR(100)` | Yes | OCR 구조화 프롬프트 버전 |

`idx_ocr_document_created`는 기존 FK 지원 인덱스로 유지하고, 최신 작업 정렬용 `idx_ocr_document_created_seq(document_id, created_at, created_sequence)`를 별도로 사용합니다.

- 성공한 신규 OCR 작업에는 실제 `engine_name`을 기록합니다.
- LLM 구조화가 실제 실행된 경우에만 `model_version`과 `prompt_version`을 기록합니다.
- 규칙 기반 구조화 경로에서는 `model_version`과 `prompt_version`이 `null`입니다.
- 기존 작업이나 구조화 단계 이전에 실패한 작업에서는 실행 metadata가 `null`일 수 있습니다.
- Provider 원문 응답, 처방전 원문 또는 API Key는 실행 metadata에 저장하지 않습니다.

`ocr_job.ai_job_id`는 공통 비동기 AI Job과 OCR 결과를 연결하기 위한 nullable FK입니다.

- FK: `fk_ocr_job_ai_job`
- 참조 대상: `ai_job.id`
- 삭제 동작: `ON DELETE SET NULL`
- unique 제약: `uq_ocr_job_ai_job`
- 기존 OCR 행: `ai_job_id=NULL` 유지
- 기존 행을 위한 synthetic AI Job이나 backfill은 생성하지 않음
- 신규 비동기 OCR 접수에서 실제 값을 연결하는 서비스 로직은 #148 범위

FK와 unique 제약은 존재하는 AI Job 참조와 OCR 영역 내부의 일대일 연결을 DB에서 보장합니다. `job_type='OCR'` 검증과 OCR·Guide·Chat 전체 영역에서 하나의 결과 row만 연결되도록 하는 검증은 #148의 Job 접수 서비스가 담당합니다.

OCR 결과 소유권은 `ai_job_id`만으로 판단하지 않고 기존 `ocr_job → medical_document → profile_id` 경로로 확인합니다.

## OCR 추출 필드

`extracted_field` 테이블은 OCR이 추출한 필드와 사용자의 확인 결과를 저장합니다.

| 컬럼 | 타입 | Nullable | 설명 |
|---|---|---:|---|
| `raw_value` | `VARCHAR(1000)` | Yes | OCR이 인식한 원문 |
| `normalized_value` | `VARCHAR(1000)` | Yes | 원문의 표기만 정리한 참고값 |
| `confirmed_value` | `VARCHAR(1000)` | Yes | 사용자가 확인하거나 수정한 최종 기준값 |
| `normalization_version` | `VARCHAR(30)` | Yes | 적용한 정규화 규칙 버전 |
| `field_type` | `VARCHAR(30)` | No | OCR 필드 종류. `MEDICATION_STRENGTH`를 포함 |
| `source_page` | `INTEGER` | Yes | 추출 근거가 있는 원본 페이지 번호. 1부터 시작 |
| `source_bbox_x` | `NUMERIC(10,2)` | Yes | 근거 영역 좌상단 x |
| `source_bbox_y` | `NUMERIC(10,2)` | Yes | 근거 영역 좌상단 y |
| `source_bbox_width` | `NUMERIC(10,2)` | Yes | 근거 영역 폭 |
| `source_bbox_height` | `NUMERIC(10,2)` | Yes | 근거 영역 높이 |

- `MEDICATION_NAME`에는 약품명 표기 정규화를 적용하며 `normalization_version`은 `rule-v1`입니다.
- LLM 경로의 `PRESCRIBED_DATE`에는 `YYYY-MM-DD` 정규화를 적용하며 `normalization_version`은 `date-rule-v1`입니다.
- `MEDICATION_STRENGTH`를 포함한 그 밖의 필드는 현재 `normalized_value`와 `normalization_version`을 생성하지 않습니다.
- OCR 원문이 없는 사용자 입력용 빈 검수 필드는 `raw_value`, `normalized_value`, `normalization_version`이 모두 `null`일 수 있습니다.
- 필수 필드(`PRESCRIBED_DATE`, `DOSE_VALUE`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`)는 OCR이 인식하지 못해도 위 빈 검수 필드(`raw_value=null`, `confirmation_status=UNCONFIRMED`) row가 항상 보장됩니다(#294) — `PRESCRIBED_DATE`(index 0)는 항상, 나머지는 이미 감지된 `medication_index`에 한해서만 채우며, 약물 자체가 하나도 감지되지 않은 경우는 포함하지 않습니다. `MEDICATION_STRENGTH`·`DOSE_UNIT`·`TIMING`은 선택 필드라 이 보장 대상이 아니며, `MEDICATION_NAME`은 계약상 빈 필드로 만들지 않으므로 이 목록에서 제외됩니다. 정본은 OCR 구조화 계층(`docs/contracts/current/ocr-medication-structuring.md`의 「부분 인식」)이고, OCR 결과를 저장하는 `ai_worker/adapters/sqlalchemy_ocr_result_store.py`는 회귀 방지를 위한 방어 계층으로만 동일 필드를 다시 채웁니다.
- 사용자 확인 전에는 `confirmed_value`가 `null`이다.
- 사용자 확인 전 `confirmation_status`는 `UNCONFIRMED`이다.
- 최종 처방에는 사용자가 확인한 `confirmed_value`만 사용한다.
- `MEDICATION_STRENGTH`는 제품 함량을 표현하며 `DOSE_VALUE`·`DOSE_UNIT`과 구분합니다.
- 제품 함량은 `100mg`, `5mg/100mg`, `1mg/mL`, `500mg/5mL`과 같은 문자열을 보존합니다.
- 확인되지 않은 제품 함량은 최종 처방에 저장하지 않습니다.

### 추출 근거 위치 (`source_*`)

Revision `159a1b2c3d4e`가 추가한 다섯 열은 그 값이 추출된 원본 문서 영역을 기록합니다(#809, REQ-OCR-014).

- 좌표계는 **OCR Provider에 입력된 이미지의 픽셀 기준**입니다. `source_bbox_x`·`source_bbox_y`는 사각형의 좌상단 모서리이며, 화면 표시 배율 보정은 소비자 책임입니다.
- `chk_field_source_location_complete`가 다섯 열이 모두 `null`이거나 모두 채워진 상태만 허용합니다. 부분 좌표는 저장되지 않으며, 검수 조회 응답의 `source_location`도 같은 조건에서만 값을 내려보냅니다.
- `chk_field_source_page`는 `source_page >= 1`을, `chk_field_source_bbox_range`는 `x`·`y`의 음수 금지와 `width`·`height`의 양수를 강제합니다.
- 좌표를 제공하지 않는 경로(사용자 수동 입력, 빈 검수 필드, 좌표 없는 Provider 응답)는 다섯 열이 모두 `null`로 남습니다.
- 현재 OCR 엔진은 인식 응답의 첫 페이지만 사용하므로 `source_page`는 항상 `1`입니다. 다중 페이지 인식은 후속 범위입니다.
- 이 좌표는 원본 대조를 돕는 UI·provenance 정보이며, 좌표가 있다는 이유로 OCR 값의 정확성을 자동 승인하거나 확정값 판단에 사용하지 않습니다.
- #809 결정에 따라 업로드 시점 EXIF 정규화본이 도입되면 좌표계 기준 이미지가 그 정규화본으로 바뀝니다. 그 시점부터 검수 화면이 표시하는 이미지와 응답의 문서 픽셀 크기도 같은 정규화본을 기준으로 하며, 정규화본이 없는 기존 문서는 좌표 기반 강조 대상에서 제외합니다.

## 확정 처방 약물

`medication` 테이블은 사용자가 확인한 약물별 확정값을 저장합니다.

| 컬럼 | 타입 | Nullable | 설명 |
| --- | --- | ---: | --- |
| `medication_name` | `VARCHAR(255)` | No | 사용자가 확인한 약물명 또는 성분명 |
| `strength_text` | `VARCHAR(100)` | Yes | 처방전에 기재된 제품 함량 |
| `dose_value` | `NUMERIC(10,3)` | Yes | 실제 1회 복용량 |
| `dose_unit` | `VARCHAR(50)` | Yes | 실제 1회 복용 단위 |
| `frequency_per_day` | `INTEGER` | Yes | 하루 복용 횟수 |
| `timing_text` | `VARCHAR(255)` | Yes | 복용 시점 |
| `duration_days` | `INTEGER` | Yes | 복용 기간 |
| `display_order` | `INTEGER` | No | 처방전상의 약물 표시 순서 |

- `strength_text`는 `dose_value`·`dose_unit`과 의미가 다른 선택값입니다.
- 확인된 `MEDICATION_STRENGTH`가 있으면 `strength_text`에 저장합니다.
- 제품 함량이 없는 처방전도 확정할 수 있습니다.

## 제품 함량 Migration rollback 정책

Revision `529b2a36b677`은 다음 schema를 추가합니다.

- `extracted_field.field_type`의 `MEDICATION_STRENGTH`
- `medication.strength_text`
- `ocr_job.prompt_version`

Production에서는 해당 revision을 downgrade하지 않고 후속 migration으로 forward-fix합니다.

비운영 환경에서 downgrade하려면 위 필드에 저장된 데이터가 없어야 합니다. 데이터가 하나라도 존재하면 migration은 constraint 또는 컬럼을 변경하기 전에 중단됩니다. 데이터 삭제나 변환이 필요하면 백업·영향 확인 및 승인된 rollback 절차를 먼저 수행해야 합니다.

## OCR–AI Job Mapping Migration rollback 정책

Revision `c3f8a12d9e47`은 `ocr_job.ai_job_id` nullable FK와 `uq_ocr_job_ai_job` unique 제약을 추가합니다.

기존 OCR 행은 `ai_job_id=NULL`로 유지하며 synthetic AI Job 생성이나 backfill을 수행하지 않습니다. `ai_job` 삭제 시 OCR 결과 행은 보존되고 `ai_job_id`만 `NULL`로 전환됩니다.

Production에서는 연결 정보를 제거하는 downgrade 대신 forward-fix를 사용합니다. 비운영 환경에서도 `ocr_job.ai_job_id IS NOT NULL`인 행이 하나라도 존재하면 migration은 제약이나 컬럼을 제거하기 전에 downgrade를 중단합니다. downgrade가 필요하면 승인된 절차에 따라 연결 정보를 백업하거나 정리한 뒤 non-null 행이 0건인지 다시 검증해야 합니다.

## Guide–AI Job Mapping Migration rollback 정책

Revision `20fd11d29ecc`는 OCR과 같은 목적으로 `guide.ai_job_id` nullable FK와 `uq_guide_ai_job` unique 제약을 추가합니다.

- FK: `fk_guide_ai_job`
- 참조 대상: `ai_job.id`
- 삭제 동작: `ON DELETE SET NULL`
- unique 제약: `uq_guide_ai_job`
- 기존 Guide 행: `ai_job_id=NULL` 유지
- 기존 행을 위한 synthetic AI Job이나 backfill은 생성하지 않음

Outbox는 30일, Job은 90일 보존이므로 이 컬럼 없이 Outbox 역조회(`get_interim_domain_reference`)에만 의존하면 31~90일 구간에서 Job이 살아있어도 rediscovery·`GET /jobs/{job_id}`가 `404`를 반환할 수 있습니다(#148 네 번째 리뷰 지적). `JobStatusService`는 `guide.ai_job_id`가 채워진 뒤에는 이 값을 Outbox 역조회보다 우선 사용합니다.

Production에서는 연결 정보를 제거하는 downgrade 대신 forward-fix를 사용합니다. 비운영 환경에서도 `guide.ai_job_id IS NOT NULL`인 행이 하나라도 존재하면 migration은 제약이나 컬럼을 제거하기 전에 downgrade를 중단합니다. downgrade가 필요하면 승인된 절차에 따라 연결 정보를 백업하거나 정리한 뒤 non-null 행이 0건인지 다시 검증해야 합니다.

## 생성 상태

- `guide.generation_status`: `PENDING | GENERATING | COMPLETED | FAILED`
- USER `chat_message.generation_status`: `NOT_APPLICABLE`
- ASSISTANT `chat_message.generation_status`: `PENDING | GENERATING | COMPLETED | FAILED`
- 같은 채팅 세션의 `message_seq`는 중복될 수 없습니다.

## RAG Source·Catalog DB 기반

### #178 Knowledge Evidence Index 선행 저장 기반

Revision `178a1b2c3d4e`는 기존 Knowledge 골격을 폐기하지 않고 다음 저장 경계를 추가한다.

- `rag_source_snapshot_member`: 하나의 unsealed `PENDING` Snapshot 안에서 Endpoint/Operation 또는 captured
  Artifact origin 하나만 선택하고 locator와 content SHA-256을 결속한다. 이후 `CURRENT` 전이가 member set을
  고정하며 index adapter는 CURRENT Snapshot만 소비한다.
- `knowledge_document.record_contract_version`: 기존 row는 `LEGACY_V1`로 보존하며 새
  `KNOWLEDGE_EVIDENCE_V1` row만 Snapshot member·external document ID·document hash·canonicalization
  version을 요구한다.
- `knowledge_chunk`: legacy external vector 필드는 nullable로 유지하고 production Chunk에는 content hash와
  normalization version을 요구한다.
- `rag_knowledge_index`: index code/version, model ref/version, dimension, `COSINE`, corpus·embedding·configuration
  hash와 member count를 보존하는 완성 artifact다.
- `rag_knowledge_index_member`: stable Chunk 좌표, Source Snapshot 결속, PostgreSQL `vector`, 개별 embedding
  SHA-256과 결정적 member order를 보존한다.

Python adapter는 Source→Endpoint→Operation→Snapshot→member→Document→Chunk를 잠가 exact-match한 뒤 한
transaction에서 전체 index를 기록하고 persisted row로 receipt를 재계산한다. 동일 code/version은 세 hash와
configuration이 모두 같을 때만 재사용하며 다른 값은 안전한 version conflict다. migration downgrade는 새
member/index 또는 production Knowledge data가 있으면 손실 전에 중단한다. 이 기반은 Proposed 계약이며
lexical/dense 조회, RRF, rerank, Evidence Gate, Retrieval Run, Evaluation과 Runtime 공개를 구현하지 않는다.

Revision `178b1c2d3e4f`는 #178 PostgreSQL Knowledge Evidence Search의 Lexical 검색(FTS 및 Trigram)을 지원하기 위해 `knowledge_chunk` 테이블에 두 개의 GIN 인덱스를 추가합니다:
- `ix_knowledge_chunk_fts_simple`: `to_tsvector('simple', chunk_text)`에 대한 GIN 인덱스.
- `ix_knowledge_chunk_chunk_text_trgm`: `chunk_text gin_trgm_ops`에 대한 GIN 인덱스 (`pg_trgm` 확장 활용).
Downgrade는 이 두 인덱스만 안전하게 drop하며 데이터는 보존합니다.

Revision `178c2d3e4f50`은 #178 Knowledge Evidence Search의 결과를 재현 가능하게 영속화하기 위해 세 테이블을 추가합니다:
- `retrieval_run`: `(job_id, node_id)` unique, variant(`RET-L|RET-D|RET-H`), status(`RUNNING|COMPLETED|FAILED`), manifest/config/filter 해시, limits, 시작/완료 시각을 보존하는 실행 헤더.
- `retrieval_signal`: Exact, Trigram, FTS, Lexical-fused, Dense의 raw 신호와 순위 및 canonical score를 보존.
- `retrieval_hit`: candidate당 1행으로 RRF 순위, 분수 receipt, final_rank, selected(`selected=true`는 pre-gate Top 5 중 Gate 통과 항목)를 보존.
Downgrade는 세 테이블을 안전하게 역순으로 drop합니다.

Revision `164f3a2b1c0d`는 #164의 후속 적재 준비를 위해 Source/Snapshot/Catalog 최소 DB 기반을 추가합니다. Revision `165a4b3c2d1e`는 수집 실행별 원본 Artifact 참조와 무결성 메타데이터를 추가하고, `165b5c4d3e2f`는 거부 원문의 안전한 추적 필드를 추가합니다. Revision `166a7b8c9d0e`는 #166의 안정 Identity, Alias 상태·출처와 Search Entry 저장 기반을 추가합니다. Revision `166b8c9d0e1f`는 기존 v2 envelope와 계산 bytes를 보존하는 불변 Catalog Set·Source·member·hash 구조를 추가합니다. 정본 `normalization_run_id`에 해당하는 D-02는 미확정이며 두 #166 revision 모두 실행 테이블·대체 FK를 넣지 않습니다.

이번 분할 범위의 ID/FK 매핑은 기존 애플리케이션 호환성을 우선해 `UUIDChar` 기반 `CHAR(36)`을 사용합니다. 신규 독립 RAG/Eval ID의 PostgreSQL native `UUID` 전환은 별도 승인 migration 범위이며, 이 PR에서 타입을 섞지 않습니다.

### #168 RAG-07B Candidate Index 영속·build transaction

Revision `168a1b2c3d4e`는 RAG-07A(#167, `ai_worker/tasks/rag/candidate_index.py`)가 계산한 순수
build 결과를 저장하는 경계를 추가한다. RAG-07A 자체는 DB에 아무것도 쓰지 않으므로, RAG-08(Ranking)과
RAG-09(Candidate Search)가 그 결과를 조회하려면 이 영속 계층이 필요하다.

- `rag_candidate_index_version`: `index_code`+`index_version` unique, `content_hash` unique(멱등성
  키), `catalog_set_id`로 `rag_catalog_set.id`를 FK RESTRICT 참조. #168 build transaction은 새 row를
  `BUILDING`으로 만들고, #583 lifecycle transaction은 완성된 `BUILDING`만 `READY` 또는 `FAILED`로
  닫는다. `(index_code) WHERE status = 'BUILDING'` partial unique index로 같은 index에 대한 동시
  build를 막고, `(index_code) WHERE status = 'READY'` partial unique index로 RAG-08/RAG-09 read path의
  active READY를 code당 최대 1개로 제한한다. `build_mode = 'LEXICAL_ONLY'`와 embedding 관련 컬럼 전부
  NULL, `HYBRID`와 전부 NOT NULL을 CHECK 제약으로 강제한다.
- `rag_candidate_index_member`: `candidate_index_version_id` FK RESTRICT, `(candidate_index_version_id,
  member_key)` unique. `product_source_snapshot_id`/`entry_source_snapshot_id`/
  `alias_source_snapshot_id`(nullable) 각각 `rag_source_snapshot.id` FK RESTRICT. `embedding`은
  `rag_knowledge_index_member`와 동일하게 pgvector `vector` 타입 nullable. #583은 READY 승격 전
  persisted row 자체를 재검증하기 위해 `lexical_storage_hash`와 `embedding_storage_hash`를 nullable
  receipt로 추가한다. 새 build는 두 receipt를 기록하고, pre-583 legacy row처럼 receipt가 없거나
  row 필드와 맞지 않으면 READY 승격에서 fail-closed된다. RAG-07A HYBRID `member_content_hash`의
  기존 provider vector tuple 의미는 바꾸지 않는다.

`backend/app/repositories/rag_candidate_index_repository.py`는 `ai_worker`를 import하지 않는
read port다 — RAG-08/RAG-09는 이 파일만으로 조회할 수 있다. 저장(build)은
`backend/app/services/rag_candidate_index_build.py`가 유일하게 `ai_worker`를 import하는 지점에서
수행하며, 전달된 member 행으로부터 각 `member_content_hash`, `member_set_hash`, count를 재계산해
claim된 값과 대조함으로써 위조를 막는다. #583 lifecycle은 같은 transaction 안에서 기존 READY를
`RETIRED`로 보존한 뒤 새 READY를 승격하고, member row 수와 count/hash 정합성이 맞는
완성된 build만 READY가 되도록 확인한다. 환경 pointer/Runtime Bundle FK 연결과 최종 release gate는
RAG-17(#181) 후속 범위다.

구현 테이블:

| 영역 | 테이블 | 설명 |
| --- | --- | --- |
| Source | `rag_source`, `rag_source_endpoint`, `rag_source_operation` | 공식 Source와 endpoint·operation metadata. Runtime 사용은 기본 비활성 |
| Snapshot | `rag_source_snapshot`, `rag_source_snapshot_verification`, `rag_source_ingestion_run`, `rag_source_ingestion_artifact` | 수집 version, checksum, parser/normalization/canonicalization version, 검증 이력, 수집 실행 이력과 원본 저장소 참조 |
| Catalog Identity | `rag_entity_identity` | `(entity_type, code_system, canonical_code)`로 Product·Ingredient의 안정 Identity를 보관 |
| Catalog 구성원 | `rag_medication_product`, `rag_medication_ingredient`, `rag_medication_alias`, `rag_medication_product_component`, `rag_medication_search_entry` | Snapshot별 제품·성분·Alias 관찰·구성성분과 검색용 선택을 보관 |
| Catalog 불변 구성 | `rag_catalog_set`, `rag_catalog_set_source`, `rag_catalog_set_member`, `rag_catalog_set_hash` | v2 manifest bytes, 전체 Source Snapshot/version, 실제 구성원 행, export/envelope hash 종류·계산 bytes를 한 Set에 결속. Python adapter는 INSERT·동일 내용 재사용만 제공하고 조회 시 전체를 재검증. 배포 Writer 권한 연결은 후속 |

D-04 Component 전환안 (`e8c41a09d652`, #166 리뷰 대상):

- `rag_medication_product_component`의 고유성은 `(product_id, display_order)`다.
  같은 Ingredient·role의 반복 행은 서로 다른 명시적 순서와 참조로 보존한다.
- `release_profile`은 nullable VARCHAR(255)이며 제공된 값만 저장한다.
  Source의 자유 텍스트에서 방출형을 추론하지 않는다.
- 같은 Snapshot의 Product·Ingredient composite FK는 유지한다. Python 검증·Repository
  transaction과 일반 제약으로 무결성을 관리하며 RLS·Trigger를 추가하지 않는다.
- 기존 순서 충돌은 migration을 중단시킨다. downgrade는 반복 행·release_profile 손실이
  발생할 때 거부한다. 세부 호환성은 [D-04 결정안](governance/decisions/2026-09-11-catalog-component-occurrences.md)을 따른다.

D-04 관찰 출처 후속안 (`166f30415263`, PR #477)은 위 #464 구조를 확장한다.
Component의 두 참조 Snapshot 열을 별도로 보존하고 Product/Ingredient 각각의 composite FK로
결속한다. 자체 상세 Snapshot을 포함한 `(product_id, source_snapshot_id, display_order)`가 새
고유성이다. `observation_json` BYTEA에는 원문 총량 그룹·관찰 키·출처·순서 계약을 보존한다.
기존 행의 참조 출처만 FK 근거로 이행하며 관찰 값을 추론하지 않는다. 출처·관찰 정보 손실이
있으면 downgrade를 거부한다. 검증·저장·복원은 Python transaction에서 수행한다.
[필드·v2/v3 인계 계약](contracts/proposed/post-mvp-1/catalog-db-integration-v2.md),
[결정 및 합의 근거](governance/decisions/2026-09-13-component-observation-handoff.md)를 함께 확인한다.
[정현우 담당 범위 승인 리뷰](https://github.com/AI-HealthCare-05/AH_05_04/pull/477#pullrequestreview-5190458759)는
HEAD `c58f09686d3a72567793ee237abeb500ab04e710`의 MFDS 매핑·총량 그룹·출처·Candidate 인계를
확인한 증빙이다. 실제 수집·MFDS 공식 의미·운영 활성화 승인을 의미하지 않는다.

D-04 상세 수집기 후속은 [상세 수집·Snapshot 생산 계약](contracts/proposed/post-mvp-1/mfds-detail-acquisition-166.md)을 따른다.
새 DB 구조 없이 별도 상세 Operation을 기존 Source Snapshot/Run/Artifact에 연결하는 구현 PR 검토 대상이다.
전체 상세 원문을 검증하며 빈 키·중복·제외 행이 있으면 실패 Run과 원문만 보존한다.
일부 행에 전체 Snapshot Receipt를 붙이거나 성공 Snapshot으로 보정하지 않는다.


`rag_catalog_set`은 현재 Catalog의 manifest·Source·member·hash를 결속하는 저장·재현 구성 단위다.
기존 v2와 관찰 v3 export를 수용한다. Set 종류 컬럼은 없으며, `RagCatalogMemberKind`의
`PRODUCT / INGREDIENT / COMPONENT / ALIAS / SEARCH_ENTRY`는 Set 안의 구성원 종류다.
`member_kind=ALIAS`는 `alias_id`로 실제 Alias 행을 참조한다. 따라서 **Alias가 Catalog Set에
포함되는 관계이며, 독립 Authority Alias Set(alias_set/alias_set_member)의 대체 관계가 아니다.**
독립 Alias Set 구현·승인·Runtime 연결 완료를 의미하지 않는다.

D-03 Crosswalk는 현재 P0 소비 경로가 없어 #166의 즉시 구현 범위에서 제외한다.
`rag_catalog_set`을 Crosswalk Set으로 재해석하거나 승인 입력 없이 매핑·빈 READY Set을
생성하지 않는다. Alias D-03a 및 D-04 원료 관찰 연결과 구분하며,
[D-03 범위 결정·공개 확인 근거·재개 조건](governance/decisions/2026-09-13-catalog-crosswalk-scope.md)을 따른다.

D-05 전체 hash 전환과 Runtime medication Catalog manifest 구성·연결은 후속 보류다.
기존 v2·관찰 v3 envelope 및 현재 저장 구조는 유지한다. Product Identity 한정 projection도
실제 필요 확인 뒤 별도 계약으로 검토하며 [답변 기록·재개 조건](governance/decisions/2026-09-13-catalog-d05-transition-scope.md)을 따른다.

Source/Snapshot 책임 경계:

| 테이블 | 책임 | Runtime 활성화와의 관계 |
| --- | --- | --- |
| `rag_source` | 공식 Source의 정적 식별자, 표시명, 라이선스·출처 표기, lifecycle 상태를 보관 | Source 등록 자체는 Runtime 사용을 의미하지 않음 |
| `rag_source_endpoint` | Source 하위 endpoint와 수집 승인 상태, endpoint 단위 runtime 사용 가능 상태를 보관 | `runtime_status`는 endpoint 사용 가능성만 나타내며 특정 Snapshot 선택은 하지 않음 |
| `rag_source_operation` | endpoint 하위 operation의 stable provenance 단위와 수집 승인 상태를 보관 | Operation은 Snapshot 생성 범위이며 Runtime Bundle의 사용 버전 선택과 분리 |
| `rag_source_snapshot` | 특정 operation 수집·정규화 결과의 불변 Snapshot과 checksum·version·record count를 보관 | `CURRENT`는 검증·최신성 상태이고 Runtime 활성 Snapshot 포인터가 아님 |
| `rag_source_ingestion_run` | 수집/정규화 실행 시도, 재시도 scope, 성공/실패/NO_CHANGE 결과를 보관 | 실행 이력이며 성공이 곧 Runtime 사용 승인을 뜻하지 않음 |
| `rag_source_snapshot_verification` | Snapshot 검증 결과를 이력으로 보관하는 최소 구조를 제공 | DB 차원의 UPDATE/DELETE 방지와 publication 상태 전이는 #323에서 강제 |

Downstream provenance 연결 기준:

| 소비 영역 | 기준 provenance key | 현재/후속 책임 |
| --- | --- | --- |
| Source 원본 | `rag_source.source_code`, `owner_name`, `license_name`, `attribution_text` | Source 자체의 정적 출처·라이선스·표기 책임. 원문 payload 저장은 #165 Raw Artifact 상세 구조에서 분리 |
| Endpoint | `rag_source_endpoint.source_id + endpoint_code` | Source 하위 API endpoint 식별. endpoint 승인·비활성 상태는 신규 수집 차단 입력이며 Snapshot 선택 기준은 아님 |
| Operation | `rag_source_operation.endpoint_id + operation_code` | stable provenance operation 단위. Snapshot version unique 기준이며, 수집 동시 실행 lock 기준과는 분리 |
| Snapshot | `rag_source_snapshot.id`, 보조 표시값 `source_version`, checksum/version 필드 | 실제 Snapshot 특정은 ID 참조가 기준. `source_version` 단독 조회는 금지하고 operation과 함께만 사용 |
| Ingestion Run | `operation_id + run_group_key + attempt_number`, nullable `snapshot_id` | 수집/정규화 실행 이력과 재시도 scope. 성공·NO_CHANGE·실패 기록이며 Runtime 활성화와 분리 |
| Verification | `rag_source_snapshot_verification.snapshot_id`, `check_name`, `verification_result`, `verified_at` | Snapshot 검증 이력 저장 구조. append-only DB 강제와 DB-owned publication 상태 전이는 #323 범위 |
| Catalog Product / Ingredient | 각 행의 `source_snapshot_id`와 `entity_identity_id` | Snapshot별 관찰 행과 안정 Identity를 분리. 같은 Identity가 여러 Snapshot에 존재할 수 있음 |
| Catalog Alias | Alias 관찰 자체의 `source_snapshot_id`와 대상 `target_identity_id` | Product/Ingredient의 Snapshot별 row ID를 대상으로 사용하지 않음. 대상 Product와 다른 Snapshot의 승인 Alias를 허용 |
| Catalog Component | `source_snapshot_id`와 같은 Snapshot의 Product·Ingredient composite FK | Product·Ingredient와 같은 Snapshot 안의 구성 관계만 허용 |
| Catalog Search Entry | Product row, Product Identity와 nullable Alias의 composite FK | `PRODUCT_NAME`은 Alias가 없고 Product 정규화값과 일치. `APPROVED_ALIAS`는 승인·활성·유효 Product Alias와 일치해야 함 |
| Catalog Set | Source/member/hash는 `rag_catalog_set.id`를 참조 | content Set은 `(schema_version, manifest_spec_version, envelope_hash)`로 재사용하되 manifest bytes와 모든 연결을 다시 대조. digest 단독 FK나 실행 ID로 사용하지 않음 |
| Candidate Index / Resolver 입력 | 안정 제품 tuple `code_system + canonical_code`, Candidate Index version/ref, Catalog manifest hash | 현재 Candidate는 tuple snapshot을 저장하고 `product_id` FK는 후속 연결. DB UUID를 공식 Identity로 사용하지 않음 |
| Evaluation evidence | `source_snapshot_ref`, `candidate_index_ref`, dataset/manifest hash | Evaluation은 문자열 ref와 manifest hash로 재현성 근거를 보관한다. 실제 Evidence/Citation FK 전체 구조는 후속 PR 범위 |

주요 제약:

- #164 최소 DB 기반의 Snapshot은 Source 전체가 아니라 Operation 단위 산출물로 둡니다. 따라서 version unique 축은 `(operation_id, source_version)`이며, 같은 Source의 서로 다른 Operation에 같은 `source_version`이 공존할 수 있습니다.
- #165의 동시 Acquisition lock은 `source_id` 단위입니다(#323 범위). 같은 Source의 서로 다른 Operation도 동시에 수집하지 않으며, Snapshot version unique 축과 수집 lock 축을 섞지 않습니다.
- 안정적인 수집 Operation은 `source_code + endpoint_code + operation_code`로 식별합니다. Evidence provenance는 `source_version` 단독이 아니라 `source_snapshot_id` 같은 snapshot 참조로 Snapshot을 특정합니다. `source_version`은 사람이 확인할 수 있는 version 값입니다.
- `rag_source_ingestion_run`은 정규 목표의 ingestion run과 normalization run을 합친 최소 실행 이력입니다. `NO_CHANGE` 재검증이 동일 Snapshot을 반복 참조할 수 있으므로 `snapshot_id` 전체 unique는 두지 않습니다.
- 이 최소 모델은 `rag-db-schema` v1.47의 Source 단위 Snapshot과 분리된 ingestion/normalization run 모델을 대체하지 않습니다. 정규 목표로 수렴할 때는 별도 Decision/Contract Freeze와 migration·테스트를 함께 갱신합니다.
- operation당 `CURRENT` snapshot은 최대 1개만 허용합니다. 여기서 `CURRENT`는 검증·최신성 상태이며, 실제 Runtime 사용 버전 선택은 Runtime Bundle에서 결정합니다. 새 Snapshot 검증 중에도 기존 승인 Bundle은 유지될 수 있습니다. 같은 operation에서 새 Snapshot을 `CURRENT`로 승격할 때는 기존 `CURRENT`를 먼저 `STALE`로 내린 뒤 새 Snapshot을 `CURRENT`로 전환합니다.
- 새 Snapshot을 `CURRENT`로 승격하는 작업은 같은 transaction 안에서 기존 `CURRENT` → `STALE` 전환과 신규 Snapshot `CURRENT` 전환을 함께 수행해야 합니다. 중간에 operation당 `CURRENT`가 2개가 되는 상태는 `uq_rag_source_snapshot_current`가 거부합니다. 현재 최소 DB 기반에는 승격 service가 없으므로 이 순서는 후속 Source ingestion/Catalog loader 구현에서 적용합니다.

Snapshot verification 상태 의미:

| 상태 | 의미 | Runtime 활성화와의 관계 |
| --- | --- | --- |
| `PENDING` | Snapshot 생성 또는 검증 대기 상태 | Runtime 사용 불가. Bundle 선택 대상이 아님 |
| `CURRENT` | 해당 operation에서 최신 검증 기준을 통과한 Snapshot | Runtime 활성 포인터가 아니며 Bundle이 별도로 선택해야 사용 가능 |
| `STALE` | 더 최신 Snapshot으로 대체되었거나 신규 사용 적격성을 잃은 과거 Snapshot | 신규 선택 대상은 아니지만 과거 provenance 재현을 위해 보존 |
| `FAILED` | 이미 생성된 candidate Snapshot이 후속 verification에서 실패해 사용 불가한 상태 | Runtime 사용 불가. 실패 이력은 verification에 보존하며 #323 정렬 범위에서 DB 보호를 강화 |

`SOURCE_VERSION_CONFLICT`는 failed ingestion run으로 기록하고 신규 Snapshot을 생성하지 않는 fail-closed 경로입니다. Snapshot `FAILED`와 Ingestion Run `FAILED`는 같은 의미가 아니며, #165 Source ingestion 계약의 실패 경계를 우선합니다.

`QUARANTINED`는 현재 `RagSnapshotVerificationStatus` 값이 아닙니다. 격리 상태가 필요하면 Source ingestion 정책과 공개 게이트를 먼저 확정한 뒤 별도 Decision/Contract Freeze와 migration·테스트로 추가합니다.

- `rag_source_snapshot`의 version, checksum, parser/normalization/canonicalization version, record count, 선행 snapshot 참조 등 불변 필드는 UPDATE할 수 없습니다.
- `rag_source_snapshot` 행은 DELETE할 수 없습니다. 재검증 결과는 `rag_source_snapshot_verification`에 새 이력으로 기록하고, 잘못된 snapshot은 새 snapshot 또는 forward-fix migration으로 정정합니다. Verification row의 DB 차원 UPDATE/DELETE 방지는 #323에서 구현합니다.
- Identity 자연키는 `(entity_type, code_system, canonical_code)`이며 이름으로 서로 다른 공식 코드를 병합하지 않습니다.
- Product·Ingredient는 공식 코드와 연결된 안정 Identity가 일치해야 합니다. Ingredient 공식 코드가 없는 기존 행은 이름으로 추정하지 않고 migration을 중단합니다.
- Alias는 안정 Identity를 대상으로 하며 `alias_source`, `review_status`, `record_status`, `is_effective`를 각각 보관합니다. 기존 `is_approved`만으로 이 값을 증명할 수 없으므로 기존 Alias가 있으면 자동 변환하지 않습니다.
- Alias의 `source_snapshot_id`는 Alias 관찰의 출처입니다. 대상 Product/Ingredient와 같은 Snapshot을 강제하지 않습니다.
- Search Entry는 Product와 같은 안정 Identity에 결속됩니다. Product 이름 Entry는 Product 정규화값, 승인 Alias Entry는 승인·활성·유효 Product Alias의 정규화값과 일치해야 합니다.
- Component는 Product·Ingredient와 같은 `source_snapshot_id`를 가져야 하며 composite FK로 DB에서 강제합니다.
- D-02 실행/Publication 식별, 불변 Set/member, hash 계산 자료 저장, 실제 Worker adapter와 원자적 commit/rollback은 이 revision에 포함하지 않습니다.
- `rejected_record_count`는 `record_count`보다 클 수 없습니다.
- `rag_source_ingestion_run.attempt_number`는 `run_group_key`가 가리키는 같은 수집 실행 안의 재시도 번호입니다. 같은 operation이어도 서로 다른 `run_group_key`의 독립 수집 실행은 attempt 1부터 다시 시작할 수 있습니다.
- `rag_source_ingestion_artifact`는 원본 바이트를 DB에 저장하지 않습니다. 접근 통제 저장소의 backend·object key, 페이지 번호, Artifact key, SHA-256, 크기와 content type만 수집 실행에 연결합니다.
- 로컬 저장 어댑터는 `sha256/{앞 2자리}/{SHA-256}.artifact` 형식의 내용 주소를 사용합니다. 완성 전 임시 파일은 참조하지 않으며 크기·checksum 검증과 파일 동기화가 끝난 뒤에만 mode `0600`의 불변 객체를 원자적으로 공개합니다. 저장소 디렉터리는 mode `0700`으로 제한합니다.
- S3 호환 비공개 저장 어댑터는 `{prefix}/sha256/{앞 2자리}/{SHA-256}.artifact`를 사용합니다. `If-None-Match: *`, SHA-256 upload checksum과 명시적으로 선택한 AES256 또는 KMS 서버 측 암호화를 요구하고, 기존 객체는 크기·content type·checksum metadata·암호화 상태가 모두 일치할 때만 재사용합니다. credential은 DB에 저장하지 않고 Worker 실행 역할 또는 표준 AWS credential provider chain으로 주입합니다.
- `NO_CHANGE`와 `SOURCE_VERSION_CONFLICT`를 포함한 모든 검증 실행은 자체 Artifact 참조를 보존합니다. Snapshot이 생성되지 않은 실행도 감사 가능한 원본 근거를 잃지 않습니다.
- 같은 수집 실행에서 페이지 번호와 Artifact key는 각각 중복될 수 없으며 Artifact 참조 행은 UPDATE·DELETE할 수 없습니다.
- `artifact_kind=RAW_RESPONSE`는 양의 페이지 번호를 가지며 거부 메타데이터를 가질 수 없습니다. `artifact_kind=REJECTS`는 페이지 번호 대신 안전한 고정 `reject_code`와 원문을 포함하지 않는 `parser_location`을 필수로 기록합니다.
- Artifact key·content type과 Snapshot 실행 metadata의 DB 길이 제한, REJECTS 위치의 제어문자, RAW_RESPONSE·REJECTS 전체의 중복 Artifact key는 파일 보존 전에 검사합니다.

Ingestion Run / Receipt 기준:

| 항목 | 기준 | 의미 |
| --- | --- | --- |
| `run_group_key` | 같은 operation 안에서 하나의 수집 실행을 묶는 재시도 scope | 같은 수집 실행의 attempt는 같은 `run_group_key`를 공유하고, 독립 수집 실행은 새 `run_group_key`를 사용 |
| attempt 중복 방지 | `(operation_id, run_group_key, attempt_number)` unique | 같은 수집 실행에서 동일 attempt가 두 번 기록되는 것을 DB가 거부 |
| 독립 실행 | 같은 `operation_id`라도 서로 다른 `run_group_key`면 `attempt_number=1` 허용 | 예약/수동 재수집/재검증 같은 독립 실행을 같은 attempt 번호로 시작할 수 있음 |
| 성공 이력 | `run_status=SUCCEEDED`, nullable `snapshot_id`, finished metadata | 수집·정규화가 Snapshot으로 귀결된 실행 기록. Runtime 활성화는 아님 |
| 부분 성공 이력 | `run_status=SUCCEEDED_WITH_REJECTIONS` | 거부 record가 있었던 실행 기록. 자동 Runtime 편입으로 해석하지 않음 |
| 실패 이력 | `run_status=FAILED`, `failure_code`, `failure_message` | Snapshot 생성 전 acquisition/normalization/schema/version-conflict 실패를 추적. 신규 Snapshot은 생성하지 않고 실패 원문 payload도 저장하지 않음 |
| 검증 이력 | `rag_source_snapshot_verification`의 `verification_result` | Snapshot 검증 결과 저장 구조를 수집 실행 record와 구분. append-only DB 강제는 #323 범위 |
| raw manifest checksum | `raw_manifest_checksum` | Raw Artifact 메타데이터 집합의 결정적 checksum. 원본 바이트/파일 목록 무결성 기준 |
| canonical checksum | `canonical_checksum` | 성공적으로 해석된 전체 record의 canonical 내용 checksum. envelope 제외·정렬·정규화 규칙은 Operation 계약과 `canonicalization_spec_version`이 고정 |

Canonicalization / Checksum 기준:

| 항목 | 기준 | 적용 범위 |
| --- | --- | --- |
| 원본 필드값 보존 | 원문 문자열의 Unicode 형태와 앞뒤 공백을 그대로 보존 | Parser가 Snapshot checksum 입력과 raw/source-derived 저장값을 만들 때 NFC·trim을 적용하지 않음 |
| 숫자형 문자열 | 숫자형 문자열을 숫자 타입으로 변환하지 않음 | `"001"`과 `1`은 서로 다른 값으로 취급 |
| null/빈 문자열/누락 | `null`, 빈 문자열, 필드 누락을 서로 다른 canonical 값으로 취급 | 감사 재현성과 schema drift 판정 기준 |
| 객체 key 정렬 | 모든 중첩 객체 key는 UTF-16 big-endian byte lexicographic comparator로 정렬 | 구현 언어의 기본 문자열 정렬에 의존하지 않음 |
| 배열 순서 | 배열 내부 순서는 원본 순서를 유지 | 객체 key 정렬과 달리 배열 원소를 재정렬하지 않음 |
| 전체 record 정렬 | Operation Primary Key로 정렬. MFDS 제품 허가정보는 `ITEM_SEQ` 원문 문자열 기준 | `ITEM_SEQ` 누락·타입 불일치·중복은 거부 |
| canonicalization version | `rag_source_snapshot.canonicalization_spec_version`에 저장 | 규칙 변경 시 기존 Snapshot을 덮어쓰지 않고 새 version으로 새 Snapshot 생성 |
| checksum NFC | 제품 Source ingestion canonical checksum에는 NFC를 적용하지 않음 | 최신 `rag-source-ingestion-v1.md`의 `mfds-product-approval@1` 규칙을 따름. Synthetic guard manifest의 NFC 해싱과 혼용하지 않음 |
| trim | 원본·checksum 입력에는 trim을 적용하지 않음 | `normalized_product_name`, `normalized_ingredient_name`, `normalized_alias_text` 같은 matching 전용 필드에만 적용 가능 |

#164 최소 DB 기반은 위 규칙의 저장 위치와 provenance 경계를 고정합니다. 실제 Parser, canonical JSON 생성, Source 수집 및 Catalog 적재 배치는 #165/#166에서 이 규칙을 따라 구현합니다.

Catalog 적재 연결성:

| 항목 | 현재 제공 기준 | 후속 책임 |
| --- | --- | --- |
| Product record 조회 | `get_product_by_record_key(source_snapshot_id, source_record_key)` | #166 적재가 원본 record key로 기존 제품 row를 찾을 때 사용 |
| Ingredient record 조회 | `get_ingredient_by_record_key(source_snapshot_id, source_record_key)` | #166 적재가 원본 record key로 기존 성분 row를 찾을 때 사용 |
| Ingredient code 조회 | `get_ingredient_by_code(source_snapshot_id, ingredient_code_system, ingredient_code)` | #166 적재가 성분 코드 기반 중복·연결을 확인할 때 사용 |
| 적재 idempotency | unique/FK/CHECK 제약과 최소 조회 interface까지만 제공 | 대량 적재 재실행의 `ON CONFLICT DO NOTHING/UPDATE`, batch upsert, 충돌 복구 정책은 #166 범위 |
| 대량 적재 성능 | row 단위 create/get 골격만 제공 | N+1 회피, bulk insert/upsert, chunk size, partial failure 처리는 #166에서 확정 |

Rollback 정책:

- Production에서는 Source/Catalog 테이블을 삭제하는 downgrade를 사용하지 않고 forward-fix migration을 사용합니다.
- 비운영 환경에서도 Source/Catalog 또는 Artifact 참조 테이블에 데이터가 하나라도 있으면 downgrade는 테이블 삭제 전에 중단됩니다.
- 빈 DB에서만 downgrade → upgrade 왕복을 허용합니다.

범위 제외:

- 실제 MFDS 네트워크 수집, Parser/Normalizer 구현, Catalog 대량 적재 및 `ON CONFLICT` 기반 upsert
- 외부 Object Storage bucket·credential의 배포 환경 연결
- DB rollback 뒤 참조되지 않은 내용 주소 객체의 보존·정리 정책과 REJECTS 보존 기간
- Source 승인·Runtime 활성화·Production 공개 승인
- RAG 검색, Resolver ranking, Preflight 정책
- Candidate 결과와 Catalog product의 FK 연결 및 `CandidateCatalogSourceRef`

## RAG Evidence·Citation 최소 DB 기반

Revision `164c5d6e7f8a`는 #164의 Evidence/Citation 후속 구현을 위해 최소 DB 기반을 추가합니다. 이 변경은 새 정본 계약이 아니라 기존 `docs/contracts/targets/post-mvp-1/rag-runtime-v1.md`와 `docs/contracts/targets/post-mvp-1/safety-result-v2.md`의 공개·근거·Citation 경계를 data schema에 흡수하는 구현 PR 범위입니다.

구현 테이블:

| 영역 | 테이블 | 설명 |
| --- | --- | --- |
| Knowledge | `rag_evidence_knowledge` | Source Snapshot에서 유래한 비환자 근거 단위의 식별자, 제목, locator, digest를 보관 |
| Evidence | `rag_evidence` | Knowledge/Product/Ingredient와 같은 Snapshot 안에서 연결되는 승인 근거 단위 |
| Rule | `rag_evidence_rule` | Evidence에 연결되는 rule-first 판단 근거의 최소 식별자와 digest |
| Guideline | `rag_evidence_guideline` | Guide·limited response·safety fallback에 연결할 guideline 근거의 최소 식별자와 digest |
| Citation | `rag_citation` | Guide/Chat/RAG/Safety target의 claim과 Evidence를 연결하는 공개 가능성 검증 결과 |

주요 제약:

- Evidence는 `source_snapshot_id`를 기준 provenance로 사용합니다. Product·Ingredient·Knowledge를 참조할 때도 같은 Snapshot 행만 연결할 수 있도록 composite FK로 강제합니다.
- `PRODUCT_FACT`는 `product_id`, `INGREDIENT_FACT`는 `ingredient_id`가 반드시 있어야 하며, 제품·성분 근거가 참조 대상 없이 저장되지 않도록 CHECK 제약으로 막습니다.
- 이번 최소 DB 기반에서 `rag_citation.release_status`는 `NOT_PUBLIC`만 허용합니다. `PUBLIC` 공개와 `authorization_status=PASS`는 실제 Citation Authorization Guard Decision/Usage FK가 연결되는 후속 migration에서 엽니다.
- Evidence 승인 전이, revision 기반 교체, Citation Authorization Guard 연결, 공개 Release Gate는 이번 최소 DB 기반 범위가 아니며 #178 Evidence Gate, #180 Citation Authorization Guard, #181 Runtime Release/Activation 후속 구현에서 확정합니다.
- 의료 claim(`claim_kind=MEDICAL`)은 `PARTIALLY_SUPPORTED`로 공개할 수 없습니다. `CONTRADICTED`, `NOT_SUPPORTED` 상태도 공개 Citation이 될 수 없습니다.
- Citation 없이 일반 의료 답변이 공개되었다고 해석하지 않습니다. 의료 claim이 있는 Guide/Chat/RAG 답변 공개는 Claim-Citation 검증과 release gate 통과가 필요합니다. 단, 의료 claim이나 source-based citation이 없는 승인된 고정 fallback은 빈 Citation Guard 없이 공개될 수 있습니다.
- Evidence/Citation 계열 row는 append-only입니다. UPDATE·DELETE는 차단하고, 정정은 forward-fix migration으로 처리합니다. revision 기반 교체 경로는 #178/#180/#181 후속 전환 설계에서 추가합니다.
- downgrade는 빈 DB에서만 허용합니다. Evidence/Citation row가 있으면 downgrade를 중단하고 Production에서는 forward-fix를 사용합니다.

민감정보 저장 경계:

- `rag_evidence_*`, `rag_citation`에는 실제 환자정보, OCR 원문 전체, 처방 원문 전체, Provider raw response를 저장하지 않습니다.
- 저장 가능한 값은 Source Snapshot/Catalog FK, target 식별자, claim key, locator, digest, enum 상태 같은 비민감 provenance metadata로 제한합니다.
- `public_excerpt`는 Guard 연결 전까지 `NULL`만 허용합니다. 공개 excerpt 저장과 검증은 #180 Citation Authorization Guard 연결 후 열며, 환자 유래 텍스트·OCR 텍스트·처방 텍스트·Provider 원문 출력 저장 위치로 사용하지 않습니다.

범위 제외:

- 실제 Retrieval 구현
- Ranking / Resolver 구현
- LLM Provider 호출
- Guide/Chat 답변 생성 로직
- Citation 화면 표시
- Safety/Fallback 문구 생성
- Evidence 품질 평가 로직
- Runtime Bundle 활성화
- Production 공개 승인

## Prescription Version 이관과 Cleanup

Revision `169a1b2c3d4e`는 Expand 단계로 `prescription_version`, `prescription_version_medication`과 임시 nullable `prescription.active_version_id`를 추가했습니다. Revision `169b2c3d4e5f`는 기존 처방과 약물을 Version 1 snapshot으로 backfill했고, `169c3d4e5f6a`는 Prescription·Candidate·Identification·Guide·Chat read를 Version 기준으로 전환했습니다. Revision `169d4e5f6a7b`는 잘못된 provenance가 0건인지 잠금 검증한 뒤 `prescription.active_version_id`, `guide.prescription_version_id`, `chat_session.prescription_version_id`를 `NOT NULL`로 고정하고 `ai_job`의 유형별 Version 조건을 CHECK로 고정합니다.

| 관계 | 제약 |
| --- | --- |
| Version sequence | `(prescription_id, version_number)` unique, `version_number > 0` |
| 활성 Version | `NOT NULL`인 `(prescription.active_version_id, prescription.id)`가 `(prescription_version.id, prescription_version.prescription_id)`를 `DEFERRABLE INITIALLY DEFERRED`로 참조하므로 다른 처방의 Version을 가리킬 수 없고 Prescription → Version → Medication 원자 생성이 가능 |
| Version Medication | `(prescription_version_id, display_order)` UNIQUE, 양수 dose·frequency·duration·display_order와 비어 있지 않은 약명 CHECK. 부모 medication_count와 자식 count의 복합 FK 및 `1..count` 슬롯 제약을 유지하고 실제 개수·내용은 Python 저장·소비 경계에서 검증 |
| Snapshot 집합 동결 | `398a/398b`의 NOT NULL count/hash와 일반 FK·UNIQUE·CHECK, Python Repository의 조립·저장 직후 fingerprint 검증, 소비 경로 재검증을 결합한다. `398e`는 legacy Trigger·함수와 `assembly_xid`를 제거한다. 과거 transaction ID 기반 동결은 현재 구현이 아니다 |
| 불변성과 삭제 | Runtime은 Version/Medication에 SELECT·INSERT만 갖고 직접 UPDATE·DELETE·TRUNCATE는 거부된다. `prescription` 부모 삭제의 기존 FK CASCADE는 유지한다. 실제 운영 적용은 forward migration과 역할 provisioning 이후에 성립 |

이관 순서는 `Expand → Dual-write → Backfill → Verify → Read cutover → Cleanup`입니다. Cleanup 이후 신규 확정 writer와 모든 현재 read는 `prescription_version`·`prescription_version_medication`만 사용하고 legacy `medication`을 더 이상 dual-write하거나 조회하지 않습니다. legacy 테이블과 과거 row는 이관 감사·구 migration backfill 원본으로 보존하며 이 PR에서 삭제하지 않습니다. `prescription_id`가 Guide·Chat에 남아 있는 것은 소유권 및 composite FK의 부모 연결용이며 결과 snapshot의 현재성 기준은 반드시 `prescription_version_id`입니다.

`prescription_version_id`는 Prescription의 활성 포인터, Guide, Chat Session과 Candidate/Identification 파생 경로에서 필수입니다. `prescription_version_medication_id`는 Candidate Search·Identification에서 필수입니다. `ai_job.prescription_version_id`는 OCR Job에는 적용할 Prescription이 아직 없으므로 반드시 `NULL`이고, 확정 처방에서 파생되는 Guide·Chat Job에는 반드시 값이 있어야 합니다. `chk_ai_job_prescription_version_by_type`과 생성 서비스·저장소 검증이 이 조건을 함께 강제하며, 공통 Job DTO만 두 유형을 표현하기 위해 nullable 표면을 유지합니다.

Cleanup 뒤 schema downgrade는 Version 링크 컬럼을 다시 nullable로 바꿀 수 있을 뿐 application rollback을 복구하지 못합니다. Cutover 이후 생성된 처방에는 legacy `medication` row가 없으므로 구버전 애플리케이션을 배포하면 약물 목록이 비어 보입니다. 따라서 구버전 writer·reader로 되돌리는 배포는 금지하고, 같은 Version schema에서 현재 애플리케이션 재배포 또는 forward-fix만 허용합니다.

Production에서는 생성된 처방 version을 제거하는 migration downgrade 대신 forward-fix를 사용합니다. PR 2 revision의 downgrade는 snapshot을 보존하는 no-op이며 재-upgrade 시 완성된 graph를 검증·재사용합니다. PR 1의 schema downgrade는 Version 또는 Version Medication row가 있으면 계속 중단됩니다. 이는 계정·환자 데이터 삭제 시 부모 Prescription에서 시작하는 runtime cascade와 구분합니다.

## Post-MVP schema-only 테이블

`knowledge_document`, `knowledge_chunk`, `guide_citation`, `chat_citation`, `ai_job_attempt`, `message_quarantine`, `dlq_outbox_event`는 migration과 SQLAlchemy 모델에는 존재하지만 현재 repository, service, API DTO와 응답에는 연결되지 않습니다. `ai_job`, `outbox_event`, `idempotency_record`는 `JobIntakeService`(#147)의 Job 접수 transaction에 연결되었고, `outbox_event`는 due row 선점·만료 claim 재선점·`WorkerMessage` 조립·Redis 발행·`claim_token` fencing 완료 경계(#219)에 연결되었습니다. 실제 OCR·Guide·Chat API DTO·응답 경로는 아직 연결되지 않았습니다(#148). 이 부분 연결을 RAG, 출처 인용, Citation·Safety 검증 또는 Track A 비동기 Job 실행 전체 완료로 해석하지 않습니다.

## Post-MVP-1 목표 스키마 — 분할 구현 중

### Track B Schedule·Occurrence DB 기반 (#199)

Revision `199a1b2c3d4e`는 `medication_schedule`, `medication_schedule_time`,
`medication_occurrence` 테이블을 추가한다. Schedule은 #169의 불변
`prescription_version_medication.id`를 FK로 참조하며 약품 snapshot당 하나만 존재한다.
Schedule time은 `(medication_schedule_id, schedule_revision, local_time)`, occurrence는
`(medication_schedule_time_id, scheduled_local_date)`를 unique로 고정한다. 상태 enum 값,
revision 양수, 종료일 조합, occurrence deadline 순서는 DB CHECK로도 제한한다.

Repository의 기본 소유권 adapter는
`prescription_version_medication → prescription_version → prescription.profile_id → SELF user_id`
parent chain을 사용하며 기존 `medication.id`로 fallback하지 않는다. 새 schedule 생성은 현재 active
Version의 본인 약품만 허용한다. 과거 Version에 이미 생성된 schedule·occurrence의 이력 조회는
같은 SELF 소유자에게 유지하고, 다른 사용자는 존재 여부를 숨길 수 있도록 `None`을 반환한다.
aware datetime은 저장 전에 UTC instant로 정규화하며 PostgreSQL `timestamptz` 컬럼에 저장한다.

이 revision의 downgrade는 세 테이블을 잠근 뒤 Track B row가 한 건이라도 있으면 중단한다. 비어 있는
개발·검증 환경에서만 occurrence → schedule time → schedule 순서로 신규 테이블을 제거한다. 실제 데이터가
생성된 환경은 downgrade로 이력을 삭제하지 않고 동일 schema에서 forward-fix한다.

### Track B Rolling Occurrence·Version 변경 처리 (#200)

Scheduler는 `Asia/Seoul`로 확인된 서비스 시간대에서 실행하며 실행일을 포함한 14개 local date만
생성한다. 활성 Prescription Version에 속한 `ACTIVE` Schedule의 현재 revision time만 대상으로 삼고,
Schedule 시작일·종료일로 범위를 자른다. `(medication_schedule_time_id, scheduled_local_date)` unique와
PostgreSQL `ON CONFLICT DO NOTHING`을 함께 사용하므로 같은 horizon을 반복하거나 여러 실행이 경쟁해도
occurrence는 중복되지 않는다. `scheduled_at`과
`max(다음 KST 자정, scheduled_at + 4시간)`인 `confirmation_deadline_at`은 UTC instant로 snapshot한다.
종료일이 지난 활성 Schedule을 `ENDED`로 전환하는 주체도 Scheduler다.
운영 scheduler는 app image의 one-shot management command
`uv run --no-sync python -m app.commands.generate_medication_occurrences`를 KST 날짜가 바뀐 뒤 최소 하루 한 번
호출한다. command는 실행마다 독립 transaction을 열어 성공 시 commit하고 실패 시 rollback하므로 cron이나
동등한 배포 scheduler가 안전하게 재시도할 수 있다. 구체적인 실행 주기는 배포 scheduler가 관리하며,
여러 실행이 겹쳐도 위 unique·conditional insert가 중복을 막는다.

Schedule 생성은 SELF 소유권과 active Version을 확인할 때 부모 `PRESCRIPTION` row를 먼저 잠근다.
처방 정정도 같은 row부터 잠그므로 active 확인과 insert 사이에 Version이 교체되는 TOCTOU를 막는다.
처방 정정 transaction은 `PRESCRIPTION → AI_JOB → domain row → OUTBOX` 잠금 순서에서 이전 Version의
`effective_at` 이후 `PENDING` occurrence만 `CANCELLED`로 바꾼다. effective 시각 이전 occurrence와
`CLOSED|CANCELLED` occurrence, Schedule·ScheduleTime 이력은 그대로 보존하고 새 Version에 Schedule이나
occurrence를 복사하지 않는다. Outbox 취소 대상은 이 transaction에서 실제 `STALE`로 전환된
`PENDING|PROCESSING|RETRY_WAIT` Job ID로 제한하므로, 이미 `COMPLETED`인 Job의 미발행 이벤트는 변경하지
않는다. 취소된 occurrence ID 목록은 B5가 같은 transaction에서 미전달 알림만
취소할 수 있는 동기 연동 경계이며, Notification 저장 구현 자체는 B5 범위다. B5 구현 PR은
`get_prescription_version_medication_invalidation_service`에서 같은 session을 사용하는 Notification 취소
adapter를 반드시 주입하고 Version 정정 transaction의 동시 취소 테스트를 추가해야 한다. Check-in·API는
B3~B4 후속 범위다.

### Track B Check-in·Audit·UNCONFIRMED 처리 (#201)

Revision `201a1b2c3d4e`는 `medication_checkin`과 `checkin_audit`을 추가한다. 현재 Check-in은
`occurrence_id` unique로 occurrence마다 하나만 저장하고 `TAKEN|NOT_TAKEN|UNCONFIRMED`, 양수 revision,
`TAKEN` 외 상태의 `taken_at IS NULL`을 DB CHECK로도 제한한다. 정정 시 현재 row의 revision을 하나 올리며
이전·이후 상태와 revision, 변경 사용자·시각을 `checkin_audit`에 append한다. Audit은 상태 변경과 같은 Python transaction에서 append하며, Runtime SELECT·INSERT 권한만 부여해
직접 UPDATE·DELETE·TRUNCATE를 거부한다. 기존 Trigger는 398d에서 제거하며 `reason_code` 컬럼이나 임의 enum을 만들지 않는다. Check-in 이력이 있는 환경은
downgrade로 두 테이블을 제거하지 않고 forward-fix한다.

Repository는 occurrence부터 `FOR UPDATE`로 잠그고 SELF parent chain을 확인한다. 최초 사용자 쓰기와 deadline
Scheduler는 동일한 occurrence unique 제약에 `ON CONFLICT DO NOTHING`을 적용하므로 경쟁해도 현재 row는
하나뿐이다. 정정은 `expected_revision`이 현재 revision과 같을 때만 Audit과 현재값을 함께 기록한다.
다른 사용자의 occurrence와 존재하지 않는 occurrence는 같은 `404` 경계로 숨기며, 사용자는
`UNCONFIRMED`를 직접 설정할 수 없다.

deadline 처리는 `confirmation_deadline_at <= now`, `PENDING`, 결과 없음인 occurrence를 최대 500개씩
`FOR UPDATE SKIP LOCKED`로 나눠 처리한다. 운영 scheduler는 one-shot command
`uv run --no-sync python -m app.commands.generate_unconfirmed_checkins`이며, 이를 60초 주기로 반복 호출하는 런타임은
`app.commands.schedule_checkin_deadlines`와 `checkin-deadline-scheduler` 서비스이며, 일반 배포 경로에서 기동·검증한다(#839).
각 실행은 독립 transaction에서 성공 시 commit, 실패 시 rollback한다. 이 런타임을 시작하지 않으면 기한이 지난
occurrence가 `PENDING`으로 남아 리포트에 `예정`으로 표시되며, 리포트는 이를 `overdue_pending_count`로만 노출한다. 소유 사용자별 미확인 backlog와
Audit 조회 Repository 경계는 B4 API가 사용한다. API DTO·OpenAPI·동기 Idempotency-Key snapshot 연결은 B4,
Notification은 B5 범위다.

Track C 연동은 `CheckinRevisionInvalidationPort.invalidate_for_checkin_revision` 동기 경계로 고정한다. 현재
`NOT_TAKEN` revision을 `TAKEN` 또는 새 `NOT_TAKEN` revision으로 정정할 때 Track B transaction 안에서 호출하며,
Track C adapter는 같은 session과 `MEDICATION_CHECKIN → SAFETY_ASSESSMENT → BARRIER_RESPONSE →
SUPPORT_ACTION_PLAN` 잠금 순서를 사용한다. Adapter는 해당 과거 revision의 Safety·Barrier 이력을 삭제하지 않고
활성 ActionPlan만 `CANCELLED`로 전환하며, 호출 실패 시 Check-in 정정·Audit과 함께 rollback된다. 새 Check-in
revision이 `NOT_TAKEN`이어도 과거 결과를 재사용하지 않고 Safety부터 다시 시작한다.

Approved Contract Freeze v4와 Authority Manifest `post-mvp-rag-evaluation-contract@2026-08-29.11`의 RAG DB schema v1.47은 다음 구조를 목표로 승인했습니다. PostgreSQL 플랫폼 전환은 완료됐고, RAG/Eval 목표 스키마는 분할 PR 단위로 migration·모델·repository를 반영합니다. 이 섹션은 구현 상태를 함께 표시하며, 실제 도입 시 expand → backfill → 검증 → read cutover → contract 순서와 rollback 계획을 migration PR에서 확정합니다. 기존 Application ID/FK와 이번 분할 PR의 신규 RAG/Eval ID는 호환을 위해 `CHAR(36)`을 사용합니다. PostgreSQL native `UUID` 전환은 별도 승인 migration 범위입니다.

| 영역 | 목표 테이블 | 목표 제약 |
| --- | --- | --- |
| 처방 버전 | Version 1 backfill·정정 Version·하위 FK·read cutover·cleanup 구현 | 활성 pointer와 Guide·Chat Version FK는 NOT NULL, 신규 writer와 현재 read는 Version snapshot 단일 기준 |
| OCR LLM provenance | OCR 구조화 실행·필드 provenance 계열 | `raw_value`, rule 정규화값, LLM 초안, 사용자 수정값, 확정값과 allowlist·schema·prompt·model·validator version 분리 |
| 복약 기록 | `medication_schedule`, `medication_occurrence`, `medication_checkin`, audit | Check-in 3결과, occurrence별 단일 현재 결과, 정정 이력 보존 |
| Barrier·Support | `safety_assessment`, `barrier_response`, `support_action_plan`, follow-up | Safety 우선, 거절과 미제출 구분, revision별 무효화 |
| 공식 Source·Catalog | `rag_source`, source approval·ingestion·normalization·snapshot·verification 계열, medication product·ingredient·component·alias | #164 최소 DB 기반은 반영 완료. source_version 상한·external_version은 #362 확정 후 별도 migration이며, Citation FK 때문에 `rag_source_snapshot.source_version`과 `rag_citation.source_version`을 같은 migration에서 함께 정렬합니다. 실제 수집·적재·Runtime 활성화·검색 연결은 후속 |
| Candidate·Identification | candidate index·search·result, append-only medication identification | candidate index 자체의 영속·build transaction은 #168로, READY lifecycle은 #583으로 반영(`rag_candidate_index_version`/`member`, 위 RAG Candidate Index 절 참고). search·result·identification은 confirmed `medication_name + nullable strength_text`만 입력, 내부 Top-K와 외부 최대 1개 분리, 사용자 확인·거절·소유권·멱등성·현재성 |
| Rule·Evidence | `rag_evidence_knowledge`, `rag_evidence`, `rag_evidence_rule`, `rag_evidence_guideline`, rule set 계열 | Evidence/Citation 최소 DB 기반은 PR #369에서 추가. 처방약–OTC Rule-first 실행, ranking, resolver, 품질 평가와 Runtime 활성화는 후속 |
| RAG 실행·안전 결과 | retrieval run·signal·hit, result·claim·citation·safety 계열, `rag_citation` | `rag_citation`은 Evidence와 동일 Source Snapshot 및 `source_version`에 묶인 claim-Evidence 비공개 저장 기반만 제공합니다. 이번 최소 DB 기반의 Evidence 상태는 `DRAFT`/`APPROVED`를 명시 입력으로만 사용하고, Citation 공개 상태는 `NOT_PUBLIC`만 사용합니다. STALE·retire·revoke lifecycle과 공개 Guard 연결은 #178/#180/#181 후속 전환 설계에서 추가합니다. 실제 Retrieval, Provider 호출, 답변 생성, Safety/Fallback 문구 생성, 화면 표시는 후속 |
| Runtime 배포 | `rag_runtime_execution_manifest`, `rag_runtime_release_bundle`, `rag_runtime_bundle_source`, `rag_runtime_environment`, `rag_runtime_environment_transition`, `rag_release_evaluation_approval` 최소 DB 기반 반영 완료 | Source Snapshot과 Evaluation Run은 FK로 결속합니다. Candidate Index는 #168로 `rag_candidate_index_version`/`member`에 영속되고 #583으로 READY lifecycle을 갖지만, `rag_runtime_release_bundle`은 여전히 `candidate_index_ref`/`version`/`manifest_hash` 문자열로만 결속합니다 — Runtime Bundle FK 연결은 RAG-17(#181) 후속 범위입니다. Evaluation PASS는 release approval 입력일 뿐 자동 Runtime 활성화가 아니며, 실제 activation·rollback·Production 공개는 후속 범위입니다. |
| RAG 실행 Context | `ai_job_intake_context`, `ai_job_execution_context`, `ai_job_execution_identification` 저장 기반 반영 완료 | Chat Intake Context와 Guide/Chat Full Execution Context가 고정한 Prescription Version·Runtime Bundle·Execution Manifest·Guard ref·Identification member를 보존합니다. Guard 물리 테이블 전까지 `runtime_guard_decision_ref`를 사용하며, Guide/Chat 202 접수 transaction, Worker 실행, currentness 재검증, `STALE` 종결과 공개 DTO 연결은 후속 범위입니다. |
| Evaluation | `eval_dataset`, `eval_case`, `eval_experiment`, `eval_variant`, `eval_run`, `eval_case_result`, `eval_metric`, `eval_failure` 최소 DB 기반 반영 완료 | `HOLDOUT`·`SAFETY_REGRESSION`·`END_TO_END_RAG`, 분모·신뢰구간과 재현 version 저장. `eval_run`은 `dataset_id + dataset_manifest_hash`가 실제 Dataset manifest와 일치해야 하고, `eval_case_result`는 Run·Case의 `dataset_id + experiment_type` 혼용을 DB에서 차단합니다. 미실행은 `execution_status=NOT_EVALUATED`, `decision_status=null`; 실행 완료(`COMPLETED`)는 `decision_status`를 반드시 기록하며 분모·표본·독립 Group 부족일 때만 `INCONCLUSIVE`입니다. Runner·Release approval·Runtime 활성화 연결은 후속 |

Evaluation의 `question_template`, `source_segment`, `non_sensitive_summary`, `non_sensitive_context`는 합성 template/segment 식별자, metric 이름·개수, enum code, artifact reference 같은 비민감 구조화 값만 허용합니다. 자유 텍스트, 모델 출력, retrieved chunk, 실제 환자정보, OCR 원문, 처방 원문은 저장하지 않습니다.

Runtime Bundle 최소 DB 기반은 `rag_runtime_execution_manifest`로 실행 manifest와 Worker/model/prompt/parser/resolver/guard reference를 고정하고, `rag_runtime_release_bundle`로 bundle manifest hash와 Candidate/Knowledge index ref/hash를 보관합니다. `rag_runtime_bundle_source`는 bundle이 선택한 `rag_source_snapshot.id`를 직접 FK로 기록합니다. `rag_release_evaluation_approval`은 `bundle_id + bundle_manifest_hash`와 `eval_run.id + decision_status`를 FK로 묶어 승인 기록이 정확한 Bundle manifest와 실제 PASS Run에서 벗어나지 않도록 하며, `rag_runtime_environment`는 active bundle id와 manifest hash를 함께 저장합니다. `rag_runtime_environment_transition`은 activation·rollback·resume·suspend 시 이전/이후 bundle pointer와 Guard Decision ref를 append-only 이력으로 보존합니다. 활성 여부의 기준 원본은 `rag_runtime_environment.active_bundle_id + active_bundle_manifest_hash` 포인터이며, `rag_runtime_release_bundle.bundle_status`에는 `ACTIVE` 값을 두지 않습니다. `rag_runtime_environment.environment_code`와 `rag_runtime_release_bundle.environment_code`는 canonical Runtime Environment 어휘(`LOCAL`, `TEST`, `CLOSED_DEMO`, `PRODUCTION`)로 제한되며 exact case-sensitive 문자열로 취급하고 CHECK 제약조건(`chk_rag_runtime_environment_code`, `chk_rag_runtime_bundle_environment_code`)으로 강제합니다(PD-799-20260918, Issue #810). #398은 최소 Environment 전이 transaction과 이력 원자성을 구현합니다. 전체 drain, mixed Worker rollback, Candidate Index 연결과 Production 공개 승인은 후속 범위입니다.

#853의 `rag_runtime_bundle_citation_approval`은 exact `(bundle_id, bundle_manifest_hash)`의
canonical child로서 #807 `PATIENT_CITATION` approval ID와 Snapshot/Source/version/environment/purpose
facts를 보존합니다. `(bundle_id, source_snapshot_id)` UNIQUE, parent exact-pair FK, Snapshot 및
Source Use Approval `RESTRICT` FK, `purpose='PATIENT_CITATION'` CHECK를 사용합니다. 이 row set은
manifest projection v2의 hash input이며 Runtime writer에는 `SELECT, INSERT`, Worker에는 read-only
조회 경계만 제공합니다. semantic UPDATE/DELETE/TRUNCATE API는 없습니다.

Runtime 전이 이력은 Runtime SELECT·INSERT 권한만 갖는 append-only 테이블이다. Python 전이 Service/Repository가 Environment→Bundle 순서로 잠그고 최신 상태를 다시 읽어 revision·포인터·governance를 비교한 뒤 포인터 변경과 이력 INSERT를 같은 savepoint에서 수행한다. `(environment_id, environment_revision)` UNIQUE가 중복 전이 이력을 막고 미지원 전이 종류는 거부한다. `398d`에서 기존 이력 Trigger·함수를 제거한다. 전체 activation drain, mixed Worker rollback 및 공개 승인은 후속 범위이며 최소 전이 transaction 구현과 구분한다.

AI Job Preflight Context 최소 DB 기반은 `ai_job_intake_context`로 Chat Safety Intake 시점의 필수 질문 digest·Prescription Version·Runtime Bundle/환경·Execution Manifest id/hash·Guard ref를 고정하고, `ai_job_execution_context`로 Guide 또는 Chat ROUTINE Full Execution 시점의 동일 Runtime 기준과 Source scope hash를 고정합니다. `ai_job_execution_identification`은 Full Context가 참조한 `MATCHED` Identification member set을 중복 없이 보존합니다. DB composite FK는 Runtime Bundle과 Execution Manifest의 id/hash 결속, Execution Context와 Intake Context의 같은 Job 결속, 그리고 `medication_identification_id`와 `prescription_version_medication_id`의 약-Identification 일치를 강제합니다. Prescription Version 동일성은 composite FK가, `MATCHED` 상태는 repository 조회 조건이 강제합니다. 이 구조는 저장 기반만 제공하며 Guide/Chat 접수 API 전환, Outbox 원자 생성, Worker 실행, 결과 commit currentness 재검증, Citation 공개 Guard와 Frontend DTO 연결은 후속 PR에서 처리합니다.

OCR Candidate Index와 Knowledge Evidence Index는 별도 version, hash, table, vector port와 테스트 경계를
가진다. pgvector는 각 경계에서 독립적으로 사용하며 Candidate vector를 의료 근거로 재사용하지 않는다.
HIRA 적용약가 데이터는 공식 제품 식별 입력·정답 원장·상호작용 근거로 사용하지 않습니다.

`OTC_IDENTIFICATION`, `OTC_EVALUATION`, `OTC_RULE_MATCH` 같은 Track D 전용 평가 모델은 목표 schema에서 사용하지 않습니다. OTC는 기존 Chat 결과·Citation을 재사용하지만 `interaction_rule`과 `rule_evidence`는 Track F 내부 결정 규칙과 근거 원장으로 유지합니다.

상세 목표는 [계약 인덱스](./contracts/README.md)의 v1 문서를 따릅니다. 각 행의 구현 상태에 명시되지 않은 목표 enum·컬럼은 현재 코드가 이미 사용한다고 설명하지 않습니다.

### Track B 생활 시간 현재 설정 (#556)

`lifestyle_times`는 인증 사용자의 SELF profile별 현재 생활 시간 설정을 한 행으로 저장한다.
`profile_id`가 PK이자 `profile.id` CASCADE FK이며 `revision > 0`, `days` JSONB array,
`updated_at`으로 구성된다. 별도 변경 이력이나 추천 결과는 저장하지 않는다.

최초 저장과 수정은 대상 SELF profile row를 먼저 잠근 뒤 현재 revision을 확인한다. PUT은
전체 교체이고 `days=[]` 초기화도 행을 삭제하지 않고 revision을 증가시킨다. JSON shape와
요일·시간·enum·상한은 Python DTO가 검증하고 DB는 행 단위 무결성만 강제한다. Runtime은
SELECT·INSERT·UPDATE만 사용하며 Source Writer에는 접근 권한을 부여하지 않는다.

구현 후보 계약은 [생활 시간 입력 v1](contracts/proposed/track-b-lifestyle-times-v1.md), 검증과 합성
Frontend fixture는 [#556 검증 기록](validation/track-b/issue-556-lifestyle-times.md)을 따른다.
이 저장으로 처방·일정·occurrence·알림·Check-in을 변경하지 않으며 추천 계산은 후속 범위다.

### Source Verification 후속 보호 (#165 / PR #323)

- 과거 `165d7e6f5041`의 Verification Trigger는 `398c`에서 제거한다. 현재는 Python 감사 INSERT와 Runtime/Writer/Management의 Verification UPDATE·DELETE·TRUNCATE 권한 회수로 이력을 보존한다.
- `snapshot-publication-approval = PASSED`는 비어 있지 않은 `verified_by`가 필요하다. 기존 익명 승인은 자동 변환하지 않으며 migration 적용 전에 검토해야 한다.
- Verification 이력이 있으면 해당 보호를 제거하는 downgrade를 차단한다.
- FAILED Snapshot도 같은 Source version의 충돌 비교에 포함하지만 `NO_CHANGE` 재사용은 금지한다. FAILED는 계보에서 제외하며, 이전 비FAILED Snapshot이 없으면 NULL이다. FAILED 저장 모델의 정본 정렬은 #164 후속 범위다.
- REJECTS Artifact는 거부 record와 1:1이며 파일·DB 저장 전 개수 일치를 검사한다.

### Source Snapshot 상태 전이 보호 (#165 / #323)

과거 165e8f706152와 	ransition_rag_source_snapshot 함수 기반 경계는 superseded되었다. 398c forward migration이 기존 Source Trigger·함수를 제거하며, Python Repository가 Operation→Snapshot 잠금·expected status·허용 전이·named publication 승인과 선택 감사의 원자성을 담당한다. Runtime은 Source SELECT만, 별도 Writer는 필요한 INSERT와 제한된 UPDATE만 갖는다. 398293a4b5c6의 Snapshot (id, verification_seal_id) FK와 CHECK, 불변 Verification의 역방향 FK가 검증된 Snapshot의 관리 역할 직접 DELETE를 차단한다. 미검증·미참조 PENDING 관리 삭제는 유지한다. 상세 계약은 [PD-398-R1](governance/decisions/2026-09-10-python-integrity-review-429.md)과 [Python Snapshot 전이](contracts/proposed/python-snapshot-transition-398.md)를 따른다.

## #398 관리 권한·감사 확장 (브랜치 구현, 리뷰 대기)

3980718293a4는 source_management_permission과 source_management_audit를 추가한다. 권한은 user_id별 서버 설정이며 감사는 actor/request_id UNIQUE, 대상별 변경 revision UNIQUE를 갖는다. 감사 대상·작업자는 삭제 후 증거 보존을 위해 대상 FK로 연결하지 않는다. 일반 Runtime/Source Writer는 이 테이블을 수정하지 못하고 관리 Writer는 감사 INSERT만 가능하다. 상세 컬럼 의미와 삭제 후 provenance 보존은 [PD-398-M1](contracts/proposed/source-catalog-management-398.md)을 따른다. Trigger·RLS·업무 DB 함수는 추가하지 않는다.

## #398 / PR #429 적용 기준

위 Python 전환 설명은 이 PR의 코드와 최신 migration head 398293a4b5c6 기준이다. AWS·운영 DB 적용 완료를 주장하지 않는다. 기존 운영 DB의 보호는 실제 적용 revision과 역할 정책으로 판단한다. 배포는 migration → verify-db-head → provision-db-roles → 서비스 시작 순서이며, 검사 실패 시 시작하지 않는다. 정적 SQL/AST 검사는 휴리스틱이고 동적 SQL 전부를 증명하지 않는다. 검증된 Snapshot 삭제 방어는 일반 FK·CHECK, 불변 이력 ACL, 실제 제한 로그인 테스트로 확인한다.

병합된 #404의 206a1b2c3d4e는 39818293a4b5 merge revision으로 기존 #398 이력과 연결된다. 인증 테이블의 신규 권한은 Runtime SELECT/INSERT 및 
efresh_session(active_jti, updated_at), password_reset_token(used_at) UPDATE만 허용한다. 처방 멱등성은 기존 idempotency_record UNIQUE·암호화 응답 저장을 사용하며 새 Trigger·RLS·저장 함수는 만들지 않는다.


### PR #429 관리 Snapshot 잠금 권한 (PD-398-R2)

`rag_source_snapshot.management_lock_marker`는 INTEGER NOT NULL DEFAULT 0이며 CHECK로 0에 고정한다. SELECT FOR UPDATE 권한을 충족하는 기술 표식으로, API 필드·검증 시각·provenance·revision·게시 승인 의미가 없다. 관리 역할은 이 컬럼만 UPDATE할 수 있고 `verified_at`/`effective_at`/seal은 직접 수정할 수 없다. 관리 row hash에서는 표식만 제외해 도입 전 hash를 유지한다. migration `3984b5c6d7e8` 적용 후 권한 provisioning을 재실행해야 기존 검증 시각 UPDATE 권한이 회수된다.

#178 migration `178a1b2c3d4e`는 Knowledge Index build가 parent chain을 `SELECT FOR UPDATE`로 검증할 수 있도록
관련 Source·Knowledge·Index row에 `knowledge_index_lock_marker INTEGER NOT NULL DEFAULT 0 CHECK (... = 0)`를
둔다. Snapshot은 기존 `management_lock_marker`를 공유한다. 전용 Builder는 이 고정 컬럼만 UPDATE할 수 있고
Source·Knowledge 업무 필드는 수정할 수 없다. Builder는 Knowledge document/chunk와 Index/member에
SELECT·INSERT만, Runtime은 같은 read set에 SELECT만 가진다. Builder 환경변수가 비어 있으면 이 선택형
권한 경계는 활성화되지 않으며 Track F 공개 상태에도 영향을 주지 않는다.

#642는 Source Snapshot/member 저장 경로의 writer에게도 같은 원칙을 적용한다. `rag_source`,
`rag_source_endpoint`, `rag_source_ingestion_artifact`의 `knowledge_index_lock_marker`에만
writer의 열 단위 `UPDATE` 권한을 추가해 member 저장 시 필요한 `SELECT ... FOR UPDATE` 잠금을
허용하고, 업무 데이터 열은 계속 차단한다(`infra/python/source_role_policy.py`). ACL을 적용하기
전에 세 컬럼이 실제로 `integer` + `NOT NULL` + 검증된 `CHECK (... = 0)`인지 먼저 확인하고,
조건을 만족하지 않으면 권한 변경 자체를 중단한다.

## #423 Schedule Audit — develop 반영 완료

Migration `423a1b2c3d4e`는 `medication_schedule_audit`와 occurrence의 nullable UTC `cancelled_at`을 추가한다. 감사 컬럼·revision/actor/unique·snapshot 의미는 [일정 정합화 v1 §3](contracts/targets/post-mvp-1/track-b-schedule-reconciliation-v1.md)을 따른다. Schedule·actor FK는 RESTRICT이며 기존 #398 역할 provisioning은 Runtime에 SELECT/INSERT만 부여해 감사 UPDATE/DELETE/TRUNCATE를 차단한다. Migration 이후 역할 provisioning을 재실행한다. DB trigger와 ORM event는 사용하지 않는다. 기존 time row는 보존하고 retire는 schedule 상태·revision으로 판정한다. 종료는 revision과 SCHEDULER audit을 같이 추가하며 기존 occurrence·Check-in·time FK를 보존한다.

기존 Schedule은 migration 시 별도 JSON baseline으로 보존하고 과거 감사로 재구성하지 않는다. 기존 CANCELLED의 알 수 없는 취소 시각은 null이다. 실제 신규 감사/취소 이력이 있으면 downgrade를 거부한다. baseline 접근·보존·실패 재시도는 [PD-423](governance/decisions/2026-09-10-schedule-audit-storage.md), 검증 범위와 후속 연동은 [#423 기록](validation/issue-423-schedule-audit.md)을 따른다. 실제 #202 일정 API·#203 알림·Frontend 완료를 뜻하지 않는다.

## #203 Notification 저장 — develop 반영 완료

`notification_record`는 occurrence FK와 `(occurrence_id, kind)` unique를 가지며 최초 알림·재알림을 각각 하나만 보존한다. kind는 `SCHEDULED|REMINDER`, status는 `PENDING|DELIVERED|CANCELLED`이며 전달·취소 timestamp와 attempt `0|1` 정합성을 DB CHECK로 강제한다. `read_at`은 전달 후 최초 시각만 저장한다. occurrence parent chain으로 SELF 소유권을 확인하며 별도 사용자·의료 본문 복제는 없다.

Migration은 `203a1b2c3d4e`이고 상세 컬럼·FK·rollback 동작은 [현재 Notification 계약](contracts/current/track-b-notifications-v1.md)의 구현 절을 따른다. Check-in·일정·처방 변경은 알림 row를 삭제하지 않는다. 부모 occurrence의 정식 삭제는 FK CASCADE로 알림을 정리하지만 부모 자체의 기존 삭제 제한은 유지한다. Notification 이력이 있으면 downgrade는 중단한다.

## Track C C1 저장 기반 — #192 / PR #310·#531 병합

최신 Track B Check-in 부모에 `safety_assessment`, `barrier_response`, `support_action_plan`,
`action_plan_followup`, `action_plan_followup_audit`를 연결한다. Check-in의 현재 revision은
변경되므로 이력의 revision은 snapshot으로 보존하며 현재 revision FK를 만들지 않는다.
Barrier는 근거 Safety의 Check-in ID·revision을 복합 FK로 결속하고, 같은 Barrier의 ACTIVE
Plan은 partial unique로 최대 하나다. Follow-up 현재값과 정정 감사는 분리한다.

SELF 소유권은 Python repository가 기존 Prescription 부모 chain으로 검증한다.
이 PR은 저장 기반·소유권 조회만 제공한다. append-only 쓰기, 최신 상태 판정·정정·무효화는
#193~#195의 Application Service/Repository transaction 연결 범위다.
신규 RLS·Trigger·업무용 DB 함수는 없고, 5개 테이블에 이력이 있으면 downgrade를 중단한다.
PR #531은 기존 `action_config_snapshot` JSONB에 저장할 HandlerConfig의 엄격 검증·저장·복원을 추가했다.
PD-192-2는 6개 최소 안내형 Support의 내부 Rule·한국어 Copy 불변 버전을 발행하고 명시적 allowlist와
로더를 연결한다. 별도 HandlerConfig 테이블·migration·RLS·Trigger는 추가하지 않는다. 기존 무버전 또는
`{}` snapshot은 자동 backfill하지 않고 복원 거부 상태로 보존한다. 공개 API와 사용자 표시 이행은 #194다.

정본: [저장 계약](contracts/proposed/track-c-storage-v1.md),
[결정/기존 합의 근거](governance/decisions/2026-09-13-track-c-storage-192.md),
[Rule·Copy 제품 승인](governance/decisions/2026-09-15-track-c-handler-config-rules-192.md),
[검증 기록](testing/track-c-storage-192.md).

### #194 지원 제안·Plan 생성 부분 구현

기존 Barrier와 support_action_plan 모델만 사용한다. Offer 저장 테이블·Plan revision·migration은
추가하지 않는다. Check-in→Safety→Barrier→Plan 잠금 후 Barrier별 ACTIVE unique를 적용하고,
서버가 승인된 rule/copy/config snapshot과 SYNC_MUTATION 응답을 같은 transaction에 저장한다.
필수 사용자 확인과 생성 현재성은 [#194 API 계약](contracts/proposed/track-c-support-plan-api-194.md)을 따른다.
완료·취소·follow-up API는 후속이며 기존 #193/#195 취소 writer는 변경하지 않는다.

### Track C Plan 종료 (#617 / PR #618 구현)

기존 support_action_plan.status 및 completed_at/cancelled_at을 사용하며 schema/migration 추가는 없다.
ACTIVE에서 단일 종료만 허용해 Check-in→Safety→Barrier→Plan 잠금과 ACTIVE 검사로 충돌을 검출한다.
기존 무효화는 ACTIVE만 취소하고 COMPLETED 이력은 보존한다. [Current 계약·PR 반영 상태](contracts/current/track-c-plan-lifecycle-617.md).

### Track C Follow-up 쓰기 연결 (#194 후속 / PR #631 구현)

기존 `action_plan_followup`과 `action_plan_followup_audit`를 사용하며 migration은 추가하지 않는다.
완료 Plan당 현재 평가 1개, 최초 revision 1, 정정 시 revision +1과 from/to 응답·revision·인증 변경자·UTC 시각을
같은 transaction에 기록한다. 완료 후 부모 흐름이 바뀌어도 과거 평가를 보존·정정할 수 있다.
Check-in → Safety → Barrier → Plan → Follow-up 잠금 순서와 Plan 잠금으로 최초 생성 경쟁을 직렬화한다.
평가·audit·암호화 멱등 snapshot은 함께 성공/rollback한다. 응답을 미루면 쓰지 않으며 기존 응답도 지우지 않는다.
Plan·Check-in은 변경하지 않는다.
최종 책임 리뷰 승인·병합은 대기 중이며 외부 공개 승인은 별도다.
상세: [Follow-up 계약](contracts/current/track-c-followup-api-194.md), [PD-194-2](governance/decisions/2026-09-16-track-c-followup-194.md).

### Track C 상황별 연결 후속 — 구현·리뷰 대상

선택적 travel_situation은 선택한 지원의 재검증·멱등 fingerprint에 사용하며 새 column을 추가하지 않는다.
계획은 기존 support_code·rule/copy/config snapshot으로 보존한다. 자료 GET은 기존 부모 관계에서
원래 occurrence·약 항목을 읽는다. [상황 선택](contracts/current/track-c-travel-situation-194.md),
[자료 조회](contracts/current/track-c-plan-resources-194.md). 새 migration·DB 함수·trigger는 없다.

## #633 피드백 저장 — Local 구현 병합, Proposed

[계약](contracts/proposed/guide-chat-feedback-v1.md), migration `633a1b2c3d4e`에서
`guide_feedback`, `chat_message_feedback`을 추가한다. 각 row는 UUIDChar id, 대상별 UNIQUE FK
(guide_id / chat_message_id, ON DELETE CASCADE), rating VARCHAR(8) CHECK, nullable comment VARCHAR(1000),
created_at·updated_at TIMESTAMPTZ를 가진다. 소유권은 부모 SELF chain으로 확인하고 별도 user_id를 복제하지 않는다.
최초 생성 후 30일 만료이며 수정은 created_at을 보존한다. 만료 후 POST는 이전 row를 제거하고 새 row를 생성한다.
created_at index는 만료 삭제, rating·updated_at·id index는 부정 피드백 검토를 지원한다.
정책은 [PD-633](governance/decisions/2026-09-16-guide-chat-feedback-633.md)을 따른다. Local 구현·제품/운영 기준은 병합됐으며 prompt 전후 비교·사람 검토·Current 승격·실사용 승인과 Production 공개는 별도다.

### #193 Local 합성 데모 provenance

새 migration/column은 없다. 기존 `safety_assessment.copy_version`·`source_version` 쌍에
전용 demo 버전을 저장하고 그 쌍은 hash-pinned rule/copy/source artifact 하나에 결속된다.
빈 증상 목록은 기존 foundation 버전을 유지한다. 과거 assessment·snapshot은 소급 변경하지 않는다.
[Proposed API·버전 계약](contracts/proposed/track-c-safety-barrier-api-193.md)을 참고한다.

## #668 Proposed: Check-in 정정 잠금 권한 보완

[잠금 권한 계약](contracts/proposed/checkin-runtime-lock-v1.md)은 safety_assessment·barrier_response에
`checkin_lock_marker INTEGER NOT NULL DEFAULT 0 CHECK (checkin_lock_marker = 0)`를 추가한다.
업무 데이터 변경 없이 PostgreSQL 행 잠금 권한을 분리하기 위한 필드이며 API에는 노출하지 않는다.
Runtime은 이 두 테이블의 SELECT/marker UPDATE와 support_action_plan의 SELECT/UPDATE(status, cancelled_at)만 받는다.
Migration·검토 상태는 [PD-668](governance/decisions/2026-09-16-checkin-runtime-lock-668.md)을 따른다.

## #670 명시적 시간 후보 — 저장 경계

[Local 후보 계약](contracts/proposed/track-b-explicit-schedule-recommendation-v1.md)은 기존 확정
PrescriptionVersionMedication을 읽고 임시 식사 종료 시각으로 계산한다. 새 DB 구조·migration은 없다.
후보와 식사 입력은 별도 저장하지 않으며, 명시적 저장 시 기존 MedicationSchedule·time·occurrence·audit와
USER_CONFIRMED source를 재사용한다. 선택 context는 기존 HMAC 멱등 fingerprint에 결속하며
일정 응답·audit에 추가하지 않는다. 기존 생활 시간 window·revision은 이 계산의 입력이 아니다.

## #713 REQUEST Authority 영속 — 구현, Proposed

[계약](contracts/proposed/post-mvp-1/request-authority-persistence-v1.md), migration `713a1b2c3d4e`에서
`rag_request_guard_authority`, `rag_request_source_decision`, `rag_request_member_decision`을 추가한다.
세 표는 그 REQUEST 시점에 실제로 발행된 authority 관측치를 남기는 append-only 증거이며, 현재 상태를
조회 시점에 해석해 만들지 않는다. 따라서 `catalog_source_approval`(운영자 기준 현재 승인 상태),
`rag_source_snapshot`의 CURRENT 상태, `rag_source_snapshot_member`(구성원 존재 사실),
`runtime_guard_decision_ref` 계열(호출자가 전달한 opaque 참조)은 이 표를 대신하지 않는다.

각 행은 UUIDChar id와 artifact identity 3열(`artifact_code`, `artifact_version`,
`artifact_content_sha256`)을 가지며 그 3열에 UNIQUE를 둔다. `artifact_content_sha256`은
`ai_worker/tasks/rag/request_authority_artifact.py`가 기존 RFC 8785 JCS canonical helper로 계산한
semantic projection digest이고, DB PK·`created_at` 같은 비결정적 값은 digest에 포함하지 않는다.
`artifact_code`는 종류별 고정값으로 CHECK하며 `decision_stage`는 CHECK `= 'REQUEST'`다.

Source·Member Decision은 Guard를 opaque 문자열이 아니라 복합 FK
`(request_guard_artifact_code, request_guard_artifact_version, request_guard_content_sha256)` →
`rag_request_guard_authority`의 UNIQUE artifact identity로 참조하며 `ON DELETE RESTRICT`다.
`actual_decision_outcome`은 NOT NULL·CHECK `IN ('PASS','FAIL')`이라 unknown/NULL을 PASS로
해석할 여지를 두지 않는다. Member 행은 기존 `source_member_identity` 계약을 lossless하게 보존해
`member_kind IN ('ENDPOINT_OPERATION','ARTIFACT')`와 종류별 필드 조합 CHECK를 갖고
`operation_code`는 계약대로 nullable이다.

`source_snapshot_id`·`source_snapshot_member_id`는 기록 사실로 보존하고 FK를 두지 않는다.
Source cleanup·retention 수명주기와 authority 증거 보존을 결합하지 않기 위한 선택이며, 정합성은
`RagRequestAuthorityRepository`의 writer 검증이 담당한다. 쓰기는 보호 테이블 경계에 따라 그
Repository 한 곳만 승인된다. Trigger·RLS·Stored Procedure·사용자 정의 DB 함수는 추가하지 않는다.

조회는 artifact identity 3열 exact equality만 제공하고 latest/CURRENT fallback을 두지 않는다.

세 표는 append-only 증거이므로 migration `downgrade()`가 무조건 drop하지 않는다.
`LOCK TABLE ... IN ACCESS EXCLUSIVE MODE`로 세 표를 먼저 잠근 뒤 행 존재를 확인하고, 하나라도
비어 있지 않으면 `RuntimeError`로 거부한다. `retrieval_run`(#596)·`user_consent`(#465)와 같은
패턴이며 검사와 drop 사이의 write race를 막는다.

artifact identity 계산과 wire contract는 Backend·AI Worker가 공유하는 순수 package
`rag_runtime/request_authority.py`가 소유한다. Backend production 코드는 `ai_worker.*`를 직접
import하지 않으며 `PD-175-20260910` 경계와 `ALLOWED_AI_WORKER_MODULES`를 변경하지 않는다.

정책은 [PD-713](governance/decisions/2026-09-17-request-authority-persistence.md)을 따르며
Current 승격은 별도다. #709 Production Reader는 이후 연결되었다
(`ai_worker/adapters/sqlalchemy_guide_evidence_authority.py`).

## #806 Per-request REQUEST Guard Runtime Binding — 구현 초안, Proposed

[계약](contracts/proposed/post-mvp-1/request-guard-runtime-binding-v1.md), migration
`806a1b2c3d4e`에서 `rag_request_guard_runtime_binding`을 추가한다. 이 표는 기존 #713의
`rag_request_guard_authority` 의미를 변경하지 않고, authoritative evaluator가 발행한
`request_guard_decision_id`별 실제 REQUEST 관측치와 runtime binding facts를 append-only로 보존한다.

행은 실제 `PASS` 또는 `FAIL`, user·operation·`REQUEST`, #810의 exact `RuntimeEnvironmentCode`,
`(bundle_id, bundle_manifest_hash)` 복합 identity, non-empty canonical `request_scope_codes`와
`scope_manifest_hash`, 기존 #713 Guard artifact identity를 함께 저장한다. `request_guard_decision_id`는
downstream repository/reader가 생성하지 않으며, 동일 user·operation의 반복 REQUEST를 구별하는 evaluator-issued
UUID다. Scope의 NFC·unique·UTF-8 byte sort·hash 재계산은 shared pure contract와 writer가 검증한다.

Runtime Bundle과 기존 #713 Guard는 artifact identity 복합 FK와 `ON DELETE RESTRICT`로 결속한다. 조회는
`(artifact_code, artifact_version, artifact_content_sha256)` exact equality만 허용하고 latest/CURRENT/newest
fallback을 두지 않는다. writer는 caller transaction을 소유하지 않으며, 동일 immutable content 재시도는
idempotent, 동일 request ID의 다른 content는 conflict로 거부한다. Trigger·RLS·Stored Procedure·사용자 정의
DB 함수는 사용하지 않는다.

AI Worker는 Backend ORM을 직접 import하지 않고 read-only adapter를 통해 persisted observation에서 기존
Citation kernel의 `RuntimeAuthorizationBinding`과 `OriginRequestGuardBinding`을 구성한다. 이 표와 seam은
Guide runtime, Citation Source/Member Decision, Receipt, orchestration, Release Gate 또는 `PUBLIC_TRACK_F`
활성화를 의미하지 않는다. PostgreSQL integration·migration·CI·required reviewer 증빙 후 Current 승격을
별도로 판단한다.

## #807 PATIENT_CITATION Source Use Approval — 구현 초안, Proposed

[계약](contracts/proposed/post-mvp-1/source-use-approval-807.md), migration
`807a1b2c3d4e`에서 `rag_source_use_approval`을 추가한다. 이 표는 Catalog 전용
`catalog_source_approval`을 확장하지 않고 Source Use Approval을 별도 historical authority로
보존한다.

정확한 lookup identity는 `source_snapshot_id`, `source_code`, `source_version`, canonical
`environment`, `purpose`, explicit `approval_version`의 6개 값이다. writer는
`Snapshot → Operation → Endpoint → Source`를 exact read해 caller의 Source 좌표를 검증한 뒤
저장한다. uniqueness는 `(source_snapshot_id, environment, purpose, approval_version)`이며 같은
semantic payload 재시도만 idempotent하고 변경 payload는 conflict로 거부한다.

`environment`는 `LOCAL | TEST | CLOSED_DEMO | PRODUCTION`, `purpose`는
`PRODUCT_IDENTIFICATION | SAFETY_ROUTING | RULE_DERIVATION | RETRIEVAL | PATIENT_CITATION`의
대소문자 구분 어휘다. usability는 명시적 evaluation time에
`valid_from <= evaluation_time < expires_at AND revoked_at IS NULL`만 평가하며 Snapshot
CURRENT/freshness를 추론하지 않는다. 철회는 `revoked_at`, `revoked_by`, `revoked_reason`의
one-way transition이고 동일 payload retry만 허용한다.

AI Worker는 Backend ORM을 import하지 않는 SQLAlchemy Core read-only adapter로 6개 identity를
exact-match 조회한다. latest/current/newest selector는 없으며, `RETRIEVAL` approval이
`PATIENT_CITATION` approval을 대신하지 않는다. Source Writer는 SELECT/INSERT와 세 revocation
column UPDATE만 갖고 Runtime/AI Worker는 SELECT만 갖는다. DB_APP_USER write set, Member Decision,
Guide/Release/Public Track F는 이 저장소의 범위가 아니다.

## #869 Citation Authorization historical authority — Target

Migration `869a1b2c3d4e` adds four append-only tables. Source Decision preserves the exact #806
request, #853/#807 approval identity, explicit evaluation time, and observed Source/Snapshot state.
Member Decision references Source Decision and preserves the exact selected member identity plus
observed Endpoint/Operation or Artifact binding state. Receipt is unique by `request_sha256`; Receipt
Selection preserves the pure request manifest order. Receipt's `(bundle_id, bundle_manifest_hash)`
composite FK pins the exact `rag_runtime_release_bundle` row. Additional composite FK/UNIQUE
constraints bind every Selection to the same request and exact Receipt/Source/Member content hashes,
while exact-read also fail-closes on request, ref, outcome, or copied selection-field disagreement.

The Worker SQLAlchemy Core store owns INSERT/exact SELECT only and never commits. Runtime ACL is
`SELECT, INSERT`; `UPDATE`, `DELETE`, and `TRUNCATE` remain denied. Any historical row blocks
destructive downgrade. This schema does not add current/latest selectors or alter the pure Citation,
#806, #807, or #853 contracts.

## #712 Assessment·Eligibility Authority 영속 — 구현, Proposed

[계약](contracts/proposed/post-mvp-1/assessment-eligibility-authority-persistence-v1.md), migration
`712a1b2c3d4e`에서 `rag_evidence_authority`를 추가한다. 발급 단위는 Production Evidence Gate를 통과한
selected hit 한 건, 즉 `(retrieval_run_id, knowledge_chunk_id)`이며 이 2열에 UNIQUE를 둔다. 같은 2열을
복합 FK로 `retrieval_hit` PK에 `ON DELETE RESTRICT`로 결속해, hit이 사라진 authority가 남지 않게 한다.

이 표는 그 평가 시점에 실제로 성립한 사실을 남기는 append-only 증거이며 현재 상태를 조회 시점에
해석해 만들지 않는다. 따라서 `catalog_source_approval`의 Catalog 전용 승인 만료일, `rag_source_snapshot`의
CURRENT 상태, `retrieval_run`의 receipt hash 계열은 이 표를 대신하지 않는다.

각 행은 네 종류의 artifact identity를 3열씩(`*_artifact_code`/`*_version`/`*_sha256`) 보존한다:
eligibility receipt, assessment artifact, verifier, validity policy. 각 digest 열은 `~ '^[0-9a-f]{64}$'`
CHECK를 갖고, assessment 3열에는 UNIQUE와 index를 둬 artifact 단위 exact 조회를 지원한다. digest는
`rag_runtime/evidence_authority.py`가 RFC 8785 JCS canonical 규칙으로 계산한 semantic projection 값이며
DB PK·`created_at` 같은 비결정적 값은 projection에 포함하지 않는다. `artifact_code`·`version`은 계약
상수이므로 caller가 임의 identity를 고를 수 없고, verifier identity는 발급을 수행한 issuer가 직접
계산한다(caller 전달 verifier ref 신뢰 금지).

유효 구간은 `evaluated_at`, `assessment_valid_from`, `assessment_valid_until` timestamptz 3열로 저장하며
표 수준 CHECK 두 개로 half-open 의미를 직접 강제한다:
`assessment_valid_from < assessment_valid_until`와
`evaluated_at >= assessment_valid_from AND evaluated_at < assessment_valid_until`.
산출 규칙은 `assessment_valid_until = min(evaluated_at + 24h, *applicable upper bounds)`이고 retry가
window를 연장하지 않는다. `24h`는 승인된 운영 상한일 뿐 의학적·데이터적 최신성 주장이 아니다.

`source_snapshot_id`·`source_snapshot_member_id`는 `ON DELETE RESTRICT` FK로 결속하고,
`content_sha256`은 `rag_knowledge_index_member`가 색인 시점에 기록한 값을 정본으로 쓰되
`knowledge_chunk.content_hash`와 일치할 때만 인정한다. `knowledge_chunk.content_hash`는 nullable이고
hydration 이후 채워지므로 단독으로는 과거 selection의 불변 binding 정본이 될 수 없다.

쓰기는 보호 테이블 경계에 따라 `backend/app/repositories/rag_evidence_authority_repository.py` 한 곳만
승인되고, runtime role에는 append-only 권한(`SELECT, INSERT`)만 부여한다. Trigger·RLS·Stored Procedure·
사용자 정의 DB 함수는 추가하지 않는다. `downgrade()`는 `LOCK TABLE ... IN ACCESS EXCLUSIVE MODE`로 먼저
잠근 뒤 행이 있으면 `RuntimeError`로 거부한다(#713·#596·#674와 같은 패턴).

조회는 `(retrieval_run_id, knowledge_chunk_id)`와 assessment artifact 3열의 exact equality 두 가지만
제공하고 latest/CURRENT fallback을 두지 않는다. 정책은
[PD-722](governance/decisions/2026-09-17-evidence-assessment-validity.md)를 따르며 Current 승격과
후속 Assessment·Eligibility Authority Reader 연결은 별도다.


#809 OCR 정규화 이미지의 API·DB 변경은 [정규화 이미지 계약](contracts/current/ocr-normalized-image.md)을 참조합니다.
