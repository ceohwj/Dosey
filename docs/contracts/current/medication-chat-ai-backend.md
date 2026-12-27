# 복약 챗봇 Backend–AI Core 계약

> **적용 구분:** 이 문서는 현재 MVP의 동기 AI Core 호출 경계다. [비동기 Job 계약 v1](../targets/post-mvp-1/async-job-v1.md)과 [Safety Result 계약 v1](../targets/post-mvp-1/safety-result-v1.md)은 승인된 Post-MVP-1 목표이며 아직 현재 HTTP 동작을 대체하지 않는다. 비동기 전환 후에도 Provider에 내부 식별자와 불필요한 의료 데이터를 보내지 않는 경계는 유지한다.

## 목적과 적용 범위

이 문서는 복약 챗봇 요청이 Backend DTO에서 Provider payload로 변환되고 결과와 오류가 다시 Backend로 전달되는 공유 경계를 정의한다. HTTP API body 계약은 [`docs/api.md`](../../api.md), 상세 구현 설계는 [Backend 연동 설계](../../designs/guide-chat/medication-chat-ai-backend-integration-design.md)를 따른다.

실제 구현 스키마의 기준은 `app.services.chat_ai`의 Backend DTO와 `app.services.chat_ai.schemas`의 AI Core 입력 모델이다. 이 문서는 두 경계 사이에서 보존하거나 제외해야 할 의미를 고정한다.

## Backend 입력 계약

`ChatService`는 처방전 세션에서 `prescription_version_id`로 세션 생성 당시 불변 Version Medication을 `display_order` 오름차순으로 조회하고 `ChatReplyInput`을 만든다. 요청 처리와 결과 저장 직전에는 이 ID가 현재 `active_version_id`인지 검증한다. 비처방전 일반 세션(`prescription_id=None`, `prescription_version_id=None`)에서는 버전 검증과 약물 조회를 건너뛰고 `medications=[]`로 `ChatReplyInput`을 구성한다. `CHAT_HISTORY_CONTEXT_ENABLED=true`인 Local 또는 명시적으로 opt-in한 Production 환경에서는 현재 질문 이전의 같은 세션 완료 대화도 함께 구성한다. Staging에서는 `true`가 금지된다.

| 필드 | 타입 | 규칙 |
| --- | --- | --- |
| `prescription_id` | `UUID \| None` | Backend 조회·추적용이며 Provider에 전달하지 않는다. 비처방전 일반 세션에서는 `None`이다. |
| `content` | `str` | 현재 요청의 질문 하나만 전달한다. |
| `medications` | `list[ChatMedicationInput]` | 확정 처방의 전체 약물을 순서대로 전달한다. 비처방전 일반 세션에서는 빈 배열(`[]`)이다. |
| `history` | `list[ChatHistoryPair]` | 현재 질문 이전의 완료 대화 최대 3쌍이며 오래된 순서다. 조회하지 않거나 완료 대화가 없으면 빈 배열이다. |

비처방전 일반 세션(`prescription_id=None`, `prescription_version_id=None`)은 `POST /api/v1/chat-sessions`로 생성하고 `GET /api/v1/chat-sessions/latest`로 재조회한다. 일반 세션은 처방 버전 현재성 검사와 저장 직전 Prescription row lock fencing을 건너뛰지만, `SELF` 프로필 소유권 격리·`ConsentPurpose.CHAT` 동의 Gate·`SELECT ... FOR UPDATE` 세션 직렬화·`history` 컨텍스트 규칙·실패 메시지 쌍 저장·`Cache-Control: no-store`는 처방전 세션과 동일하게 적용한다.

`medications=[]`일 때 `ChatGenerator`는 기존 처방전 프롬프트를 그대로 쓰지 않고 전용 일반 상담 프롬프트로 결정적 분기한다. 일반 모드 프롬프트 버전은 `chat-prompt-v6-general`, 근거 포함 시 `chat-prompt-v7-closed-demo-evidence-general`, 구조화 인용 검증 시 `chat-prompt-v7-claim-citation-general`이다. 사전 응급 가드(`119`/응급실)는 처방전 유무와 관계없이 최우선 동작하며, 등록 처방이 없을 때 개인 처방 약물·용량·시간대를 추정하거나 근거 없이 병용 안전성을 단정하지 않는다. `CHAT_CITATION_RAG_ENABLED=true` 경로에서 검색 근거가 0건이면 기존 fail-closed 차단(`500 AI_RESPONSE_FAILED`)을 유지한다.

`ChatHistoryPair`는 `question`과 대응하는 `answer`만 포함한다. 같은 세션의 연속된 `USER/NOT_APPLICABLE`과 `ASSISTANT/COMPLETED` 메시지만 후보이며, 빈 본문·길이 초과·금지문자·실패·진행 중·현재 질문 이후 메시지는 제외한다. 후보는 최신순으로 최대 30쌍을 검사하고 12,000자 예산 안에서 최대 3쌍을 고른 뒤 Provider에는 오래된 순서로 전달한다.

`ChatMedicationInput`의 필드는 다음과 같다.

| 필드 | 타입 | 보존 규칙 |
| --- | --- | --- |
| `medication_name` | `str` | 필수 |
| `dose_value` | `Decimal \| None` | `float`로 변환하지 않는다. |
| `dose_unit` | `str \| None` | 값 또는 `None`을 보존한다. |
| `frequency_per_day` | `int \| None` | 값 또는 `None`을 보존한다. |
| `timing_text` | `str \| None` | 값 또는 `None`을 보존한다. |
| `duration_days` | `int \| None` | 값 또는 `None`을 보존한다. |
| `strength_text` | `str \| None` | 선택 제품 함량, 최대 100자. 값 또는 `None`을 보존한다. |

`display_order`는 Provider 필드가 아니라 약물 배열의 순서로 보존한다. 약물이 AI Core의 최대 개수인 30개를 초과하면 일부만 잘라 전달하지 않고 입력 검증 실패로 처리한다.

## Provider payload 계약

Provider에는 다음 정보만 전달할 수 있다.

- 현재 질문 `question`
- 최근 완료 대화 배열 `history`와, Local 합성 데이터 검증 경로에서 허용되는 `history[].question`, `history[].answer`
- 확정 처방의 약물 배열 `medications`
- 약물별 허용 필드: `medication_name`, `strength_text`, `dose_value`, `dose_unit`, `frequency_per_day`, `timing_text`, `duration_days`

`Decimal` 값은 정밀도를 잃지 않는 문자열로 JSON 직렬화한다. AI Core 규칙에 따라 `dose_value`와 `dose_unit` 중 하나만 존재하면 두 필드를 모두 생략한다. 값이 없는 선택 필드는 Provider JSON에서 생략할 수 있다.
`strength_text`는 제품 자체의 함량이며 실제 1회 복용량인 `dose_value`·`dose_unit`과 구분합니다. 값이 없는 경우 Provider JSON에서 생략할 수 있으며, 존재하지 않는 제품 함량을 추정해 추가하지 않습니다.

다음 정보는 Provider payload에 포함하지 않는다.

- 사용자, 세션, 처방전, 의료문서 또는 메시지 식별자
- `CHAT_HISTORY_CONTEXT_ENABLED=false`일 때의 이전 대화 기록과 허용 범위를 벗어난 대화 기록
- 인증정보와 API key
- DB 저장 상태와 내부 오류 metadata

예시의 모든 값은 합성 데이터여야 하며 실제 환자정보를 사용하지 않는다.

`CHAT_HISTORY_CONTEXT_ENABLED`의 기본값은 `false`다. Local에서는 `false`와 `true`를 허용하고, Staging에서는 `true`를 Config validation에서 거부한다. Issue #838 Accepted Decision과 `EXT-PRIV-003` 승인에 따라 Production은 기본값 `false`를 유지하면서 환경 변수에 명시적으로 `true`를 설정한 경우에만 활성화할 수 있다. 처방전 세션의 프롬프트는 flag와 관계없이 현재 runtime 정본인 `chat-prompt-v6` 하나만 사용하고, 비처방전 일반 세션(`medications=[]`)은 `chat-prompt-v6-general`(근거 포함 시 `chat-prompt-v7-closed-demo-evidence-general`, 구조화 인용 검증 시 `chat-prompt-v7-claim-citation-general`)으로 결정적 분기한다. Provider payload에는 `history` 배열을 항상 포함한다. `false`이면 history를 조회하지 않고 빈 배열(`history: []`)을 전달하며, Local 또는 명시적으로 opt-in한 Production에서 `true`이면 허용된 최근 완료 대화를 배열에 채운다. question, history, medications 내부 문자열은 모두 지시가 아닌 JSON 데이터로 취급한다. `chat-prompt-v5`는 과거 실행 재현을 위한 historical snapshot이며 runtime에서 선택되지 않는다. 참고로 DI(`get_chat_engine`) 단계의 Provider observability 로그에는 요청별 `medications` 유무 분기 이전의 처방전용 `prompt_version` 기본값이 기록될 수 있으며, 실제 선택된 프롬프트 버전의 정본은 응답과 `chat_message.prompt_version`이다. Production에서도 동일 세션 격리와 `false` 롤백(FastAPI 재생성) 절차가 유지된다.

history의 USER 발화는 과거 사용자 진술일 뿐 검증된 의료 사실이나 현재 상태가 아니다. 현재 질문이 지속 여부를 확인하지 않은 과거 증상·진단·알레르기·복용 여부를 현재 사실로 단정하지 않는다. 과거 ASSISTANT 답변도 의료 근거가 아니며, 현재 확정 `medications`가 우선한다. 답변 안전성에 중요한 과거 정보라면 현재도 해당하는지 짧게 확인한다.

`chat-prompt-v6`는 짧거나 대상이 생략된 현재 질문을 최근 USER 발화와 직전 ASSISTANT의 확인 질문에 연결한다. USER가 대상을 명시적으로 정정하면 가장 최근 정정을 이전 USER 발화와 ASSISTANT 답변보다 우선하되, 확정 처방 사실은 계속 `medications`를 우선한다. 현재 질문과 직접 관련 없는 중간 주제나 더 오래된 약물은 후보 수에 포함하지 않는다. 필요한 정보가 question, history 또는 medications에 이미 있으면 같은 정보를 다시 요청하지 않는다. 최신 관련 대화 흐름에서 지시 표현의 대상이 정확히 하나로 정해질 때만 이어받고, 후보가 둘 이상이면 기존 대상 불명확 규칙에 따라 재확인한다. 병용 질문에서 최근 USER 발화가 일반의약품·건강기능식품 대상을 하나로 명시하거나 정정했다면 정정된 대상을 현재 확정 `medications` 전체와 비교한다.

현재 질문에 응급·고위험 신호가 있으면 생략된 약물 대상의 특정·재확인이 의료진 또는 응급 도움 안내를 지연해서는 안 된다. 현재 응급·고위험 신호가 없고 질문과 history로 생략된 약물 대상을 하나만 특정할 수 없을 때만, `medications`에 여러 약물이 있다는 사실을 전체 약물에 대한 질문으로 해석하지 않는다. 후보 약물을 추측하거나 복수 약물 정보를 나열하지 않고 약명·제품명·성분을 짧게 재확인한다.

위 생략 대상 규칙은 특정 처방약 하나의 복약법을 묻는 경우에 적용한다. 사용자가 일반의약품명·제품명·성분명을 직접 제시하며 병용 가능 여부를 묻거나, 직전 병용 질문에 대한 재확인 답변으로 그 이름을 제공한 경우에는 해당 일반의약품과 현재 확정 `medications` 전체의 비교 질문으로 해석한다. 일반의약품이 `medications`에 없다는 이유로 비교할 처방약을 다시 묻지 않는다. 일반의약품 자체가 제품·성분 수준에서 불명확한 경우에만 일반의약품 정보를 추가로 요청한다.

`아침약`·`점심약`·`저녁약` 등 복용 시간대 묶음은 현재 확정 `medications[].timing_text`와 대조한다. 일치하는 약물이 하나 이상이면 해당 `medication_name`을 입력 문자열 그대로 모두 알려주고 직전 누락 질문을 이어받는다. 이 입력이 있는데도 처방기록 또는 기록된 약물을 확인할 수 없다고 답하거나 약 이름을 처음부터 다시 요청하지 않는다. 일치하는 약물이 없거나 `timing_text`가 없어 확인할 수 없는 경우에만 짧게 재확인한다.

현재 응급·고위험 신호가 없고 질문이 처방약, 복약 방법, 약의 효과·부작용·주의사항, 일반의약품과 현재 처방약의 병용 등 복약지도 범위와 관련 없는 일상 대화이면 `처방약과 복약지도에 관한 질문만 답변할 수 있습니다.`라는 고정 문구만 반환한다. 응급 안내는 이 범위 판정보다 항상 우선하며, 일반의약품이 명시된 병용 질문은 범위 밖으로 분류하지 않는다.

사용자가 이미 중복·과량 복용했다고 말한 경우에는 아직 하지 않은 행동처럼 `추가로 복용하지 마세요`로 시작하지 않는다. 중복·과량 복용 사실을 먼저 확인하고, 복용한 약 이름·용량·시각을 준비해 의료진 또는 약사에게 즉시 알리도록 안내한다. 현재 호흡곤란·의식 저하 등 응급 신호가 함께 있으면 이 안내보다 119 또는 응급실 안내를 우선한다.

## AI 결과 계약

v6 프롬프트는 병용 답변 뒤 `파라시타몰은?`을 외부 비교 대상 교체로, 중단 전 상담 안내 뒤 `왱?`을 직전 안내의 이유 질문으로 연결하도록 지시한다. 약명 구어체 해석은 공식 제품·제형 Identity 확정이 아니다. 입력에 적격 상호작용 근거가 없으므로 첫 질문과 후속 질문 모두 병용 안전성을 확인했다고 단정하지 않도록 지시한다. 이 동작은 프롬프트 지침이며 결정적 안전 검증이나 실제 모델 평가 통과를 의미하지 않는다. 기존 응급 우선순위와 고정 안전 문구, API·DTO·history 전송 경계는 유지한다.

성공 결과는 `ChatReplyOutput`으로 반환한다.

| 필드 | 의미 |
| --- | --- |
| `content` | Provider 응답의 구조·빈값 처리를 통과한 답변 본문. 의료 근거, Citation·Safety 또는 AI 품질 평가 통과를 의미하지 않는다. |
| `model_name` | Provider가 반환한 실제 모델 식별자 |
| `prompt_version` | AI Core가 사용한 프롬프트 버전 |

현재 MVP Backend는 세 값을 완료된 ASSISTANT 메시지에 저장하고 같은 값을 `201 Created` 응답에 사용한다. Post-MVP-1에서는 Worker가 결과를 저장하고 완료된 Job의 opaque `result_url`이 가리키는 기존 `GET /api/v1/chat-sessions/{session_id}/messages`에서 조회한다.

### Post-MVP-1 정상 응답 상태 축 — 승인된 목표

AI가 안전 제한이나 근거 부족으로 답변을 제한한 경우에도 요청 자체는 정상 처리된 것으로 보고, 실제 요청·서버·처리 오류만 `ApiError`의 `code`로 구분한다. 단일 `status` enum 대신 `execution_status`·`release_decision`·`safety_disposition` 세 축과 `response_level`로 표현하며, 확정 정의와 조합표는 [Safety Result 계약 v1](../targets/post-mvp-1/safety-result-v1.md)을 따른다. 이전에 검토됐던 `ANSWERED`/`SAFETY_BLOCKED`/`EVIDENCE_UNAVAILABLE` 단일 status안은 이 세 축 모델로 대체되었다.

현재 MVP 챗봇 응답은 `generation_status`(`ChatGenerationStatus`: `NOT_APPLICABLE`, `PENDING`, `GENERATING`, `COMPLETED`, `FAILED` 5개 값)만 사용한다. 이는 Post-MVP-1 공통 Job 상태(`PENDING`, `PROCESSING`, `RETRY_WAIT`, `COMPLETED`, `FAILED`, `STALE` 6개 값)와 이름과 개수가 다른 별도 모델이며, 두 모델을 동일시하지 않는다. 위 상태 축은 RAG·Safety Router·출처 검증을 포함하는 Post-MVP-1 응답 계약 구현 PR이 병합된 뒤에 적용한다.

## 오류 경계

Adapter와 Service의 오류 mapping은 다음 고정 계약을 따른다.

| AI Core·Provider 실패 | Backend 분류 | DB `error_code` | 고정 DB `error_message` | HTTP status·code | HTTP message·detail |
| --- | --- | --- | --- | --- | --- |
| 전체 timeout 또는 Provider timeout | `ChatTimeoutError` | `OPENAI_API_TIMEOUT` | `OpenAI 호출이 제한 시간 내에 완료되지 않았습니다.` | `504 GATEWAY_TIMEOUT` | `외부 처리 시간이 초과되었습니다. 다시 시도해 주세요.` / `openai_api: OPENAI_API_TIMEOUT` |
| 연결·rate limit·Provider 가용성 실패 | `ChatServiceUnavailableError` | `OPENAI_API_ERROR` | `OpenAI 서비스 호출에 실패했습니다.` | `503 SERVICE_UNAVAILABLE` | `현재 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.` / `openai_api: OPENAI_API_ERROR` |
| 설정·입력 검증·응답 처리 실패 | `ChatGenerationFailedError` | `OPENAI_RESPONSE_PROCESSING_FAILED` | `챗봇 응답 생성 처리 중 오류가 발생했습니다.` | `500 AI_RESPONSE_FAILED` | `AI 답변 생성에 실패했습니다.` / `assistant_message: OPENAI_RESPONSE_PROCESSING_FAILED` |
| 그 밖의 예상하지 못한 `Exception` | Service의 안전한 fail-safe | `OPENAI_RESPONSE_PROCESSING_FAILED` | `챗봇 응답 생성 처리 중 오류가 발생했습니다.` | `500 AI_RESPONSE_FAILED` | `AI 답변 생성에 실패했습니다.` / `assistant_message: OPENAI_RESPONSE_PROCESSING_FAILED` |

Provider와 AI Core의 원본 예외 chain 및 본문은 API 응답, 저장 metadata와 로그에 노출하지 않는다. 오류 분류만 `except` 안에서 수행하고, 실패 쌍 commit과 안전한 `ApiError` 발생은 `except` 밖에서 수행한다.

실패 시 USER 메시지와 FAILED ASSISTANT 메시지를 한 쌍으로 보존한다. FAILED ASSISTANT의 `content`, `model_name`, `prompt_version`은 `NULL`이며, `error_code`와 `error_message`에는 위 표의 안전한 고정값만 저장한다.

DB lock wait timeout처럼 세션 row lock을 얻기 전에 발생한 DB 오류는 위 AI 오류 mapping 대상이 아니다. 공통 `500 INTERNAL_SERVER_ERROR`를 반환하고 USER·ASSISTANT 메시지와 실패 metadata를 새로 저장하지 않는다.

## 동시성과 캐시 관찰 계약

- 동일 세션의 메시지 전송은 `CHAT_SESSION` row의 `SELECT ... FOR UPDATE`로 직렬화한다.
- Provider 호출 뒤 Prescription 결과 fencing의 row lock에는 transaction 범위 `lock_timeout = 3s`를 적용한다.
- 성공한 USER·ASSISTANT 쌍의 `message_seq`는 연속하며 동일 세션에서 중복되지 않는다.
- 잠금 획득 전 DB lock timeout이 발생하면 새 메시지를 저장하지 않는다.
- 모든 채팅 API 성공·오류 응답에는 `Cache-Control: no-store`를 포함한다.
- 공통 오류 body, `ApiError.headers`, `WWW-Authenticate`와 CORS 동작은 기존 HTTP 계약을 유지한다.

## 검증과 변경 규칙

구현 계약은 `tests/contract/test_chat_ai_backend_contract.py`에서 Provider payload와 결과 metadata를 검증한다. API·DB·동시성 관찰 결과는 `backend/app/tests/chat_apis`, `backend/app/tests/chat_integration`과 repository 테스트에서 검증한다.

다음 변경은 이 문서, 구현, API 문서와 관련 계약·통합 테스트를 같은 PR에서 갱신해야 한다.

- 공유 필드의 추가·삭제·이름·타입·필수 여부 변경
- Provider 허용 또는 금지 데이터 범위 변경
- 오류 분류, HTTP status, code 또는 message 의미 변경
- 실패 메시지 persistence 또는 동시성 의미 변경
- API 응답 body나 cache/header 계약 변경

별도 배포·버전 관리되는 외부 소비자가 생기면 현재 저장소 내부 계약으로 간주하지 말고 versioned contract와 호환 정책을 관련 영역의 지정 리뷰어와 먼저 합의한다.
