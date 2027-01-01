# OCR 약품 행 구조화 계약

> 상태: Current runtime. PR #96에서 feature flag 기반 비-RAG LLM 구조화 경로가 구현됐고 기본값 `false`는 미구현이 아니라 기본 비활성화를 뜻한다. Approved v4에서 추가한 최소 전송 allowlist, raw/rule/draft/corrected/confirmed provenance, Worker 이관과 실패 복구는 [OCR 비-RAG LLM 구조화 목표 계약](../targets/post-mvp-1/ocr-llm-structuring-v1.md)의 미구현 범위다.

> #453 개정안: 기존 비-RAG LLM 구현을 `ocr_runtime.llm`으로 공유하고 Worker factory에 연결했다.
> 기존 feature flag 기본값 false를 유지하며 Local 전용 제한은 없다. 새 동의·철회·전송 최소화는
> 이번 이관 범위에 추가하지 않고 리뷰에서 필요 시 별도 이슈로 진행한다. 목표 계약의 미구현
> 항목을 완료로 표시하지 않는다. [범위 정정 기록](../proposed/ocr-llm-worker-consent-453.md)

> #144 변경 상태: 작업 브랜치 구현·로컬 검증 완료, 담당 리뷰·CI·병합 대기.
> 아래 빈 검수 필드 변경은 이 PR의 코드와 일치하는 계약 개정안이며,
> 병합 전 develop의 실행 동작이나 승인 완료를 선언하지 않는다.
> [Decision](../../governance/decisions/2026-09-08-ocr-empty-review-fields-144.md) · [검증 증빙](../../testing/optional-review-fields-144.md)

## 목적

OCR 원문을 약품별 필드로 구조화하면서 정상 약품 누락과 안내문
오탐을 함께 최소화한다. 구조를 확신할 수 없는 값은 자동 확정하지
않고 사용자 확인 대상으로 유지한다.


## 현재 구조화 경로

- feature flag 기반 LLM 경로와 규칙 기반 구조화 경로 선택은 현재 Backend 실행 경로에 구현되어 있습니다. LLM 실패 시 규칙 기반 경로로 자동 전환하지 않습니다.
- `OCR_STRUCTURE_LLM_ENABLED`의 기본값은 `false`입니다.
- 비활성화 상태에서는 CLOVA OCR token을 기존 규칙 기반 구조화기로 처리하며 OpenAI에 전달하지 않습니다.
- 활성화 상태에서만 CLOVA OCR 전체 token을 OpenAI Responses API Structured Outputs에 전달합니다.
- LLM 구조화 결과는 `ocr-structure-prompt-v3` 스키마를 따르며 OpenAI 요청은 `store=False`로 실행합니다.
- 규칙 기반 경로에서는 OCR 작업의 `model_version`과 `prompt_version`을 `null`로 기록합니다.
- LLM 경로에서는 실제 모델 ID와 프롬프트 버전을 기록합니다.
- Production Compose도 해당 설정의 기본값을 `false`로 유지합니다.

## CLOVA General OCR 최소전송 계약

현재 OCR 인식 Provider는 CLOVA General OCR API V2입니다. 처방전 파일 자체는
문자 인식을 위해 전송해야 하지만, Backend 저장소의 파일 식별자와 도메인
metadata는 Provider 요청에 포함하지 않습니다.

multipart 요청은 다음 두 part만 사용합니다.

- `file`
  - 처방전 파일 byte
  - 검증된 MIME type
  - 원본 파일명이나 `object_key` 대신 형식별 고정 파일명
    `document.jpg`, `document.png`, `document.pdf`
- `message`
  - `version`: `V2`
  - `requestId`: 호출마다 Backend가 생성한 UUID
  - `timestamp`: 호출 시각의 Unix epoch milliseconds
  - `lang`: `ko`
  - `images`: `format`과 고정값 `name=document`만 포함하는 단일 항목

다음 정보는 CLOVA 요청 payload에 포함하지 않습니다.

- Backend 저장 경로, `object_key`와 원본 파일명
- 사용자·Profile·Job·문서·처방 식별자
- 내부 상태, 오류와 추적 metadata
- 다른 Provider의 Prompt, 모델 또는 구조화 설정

`X-OCR-SECRET`은 인증 Header로만 전달하며 payload에 복제하지 않습니다.
요청·응답 body, 이미지 byte, 파일명·경로·`object_key`, Secret과 OCR 원문은
일반 로그와 Provider 호출 증빙에 기록하지 않습니다. 로그 경계는
[Local Live Provider 호출 증적 계약](./live-provider-call-evidence.md)을 따릅니다.

이 계약은 현재 General OCR 경로에만 적용합니다. Template OCR 도입과
전용 payload는 별도 승인·구현 범위입니다.

## Timeout 계약

다음 기호를 사용합니다.

- `C`: `CLOVA_OCR_TIMEOUT_SECONDS`, 기본 20초 — CLOVA OCR 개별 상한
- `S`: `OCR_STRUCTURE_TIMEOUT_SECONDS`, 기본 30초 — LLM 구조화 개별 상한
- `E`: `OCR_STRUCTURE_LLM_ENABLED`가 `true`이면 1, 아니면 0
- `M`: `OCR_RESPONSE_MARGIN_SECONDS`, 기본 5초 — 실패 상태 저장과 응답 생성 여유
- `L`: `OCR_LOCAL_PROCESSING_RESERVE_SECONDS`, 기본 3초 — 파일 읽기·응답 파싱·구조화 결과 변환·필드 저장 예약
- `D`: `OCR_REQUEST_DEADLINE_SECONDS`, 기본 60초 — OCR 요청 전체 deadline

`D`는 요청 시작부터 응답 생성까지의 예산이며 **monotonic clock으로 강제**합니다.
wall clock 변경의 영향을 받는 `datetime.now()`로 계산하지 않습니다.

Provider 경로의 hard stop은 `D - M`입니다. CLOVA 호출 직전에 남은 예산을 다시 계산해
`min(C, 남은 예산)`을 개별 timeout으로 적용하고, 남은 예산이 0 이하이면 Provider를
호출하지 않고 종료합니다.

구조화기 호출 직전에도 남은 예산을 확인해 0 이하이면 호출하지 않습니다.
현재 구조화기의 개별 timeout은 단축하지 않고 `S`를 그대로 사용합니다.
아래 기동 검증이 개별 상한의 합을 `D` 안으로 보장하기 때문입니다.

### 기동 검증

다음을 만족하지 않으면 애플리케이션이 기동하지 않습니다.

`C + E×S + M + L <= D`

기본값 기준입니다.

| 조합 | 필요 예산 | `D=60` |
| --- | --- | --- |
| LLM 비활성 | `20 + 0 + 5 + 3 = 28` | 허용 |
| LLM 활성 | `20 + 30 + 5 + 3 = 58` | 허용 |

개별 timeout을 변경하면 이 식을 다시 계산해야 하며, `D`를 바꿀 때는 reverse proxy의
upstream read timeout도 같은 배포 변경으로 갱신합니다.

### Reverse proxy

Backend가 비스트리밍 응답을 사용하는 동안 reverse proxy의 upstream read timeout은
`D`보다 커야 합니다. Production 배포가 사용하는 `infra/nginx/prod_http.conf`,
`prod_https.conf`, `prod_cloudfront.conf`는 `proxy_read_timeout=75초`를 명시해 기본
`D=60초`보다 크게 둡니다. CloudFront를 사용하는 경우 origin response timeout도 75초로
설정합니다. `D`를 75초 이상으로 변경할 때는 적용 중인 Nginx 설정과 CloudFront timeout을
같은 변경에서 더 크게 갱신해야 합니다. `infra/nginx/default.conf`는 Production 배포
template이 아니며 이 timeout 보장을 제공하지 않습니다.

## 제품 함량과 복용량 구분

| 필드 | 의미 | 예시 |
| --- | --- | --- |
| `MEDICATION_NAME` | 처방전에 기재된 약물명 또는 성분명 | `복합정` |
| `MEDICATION_STRENGTH` | 제품 자체의 함량 | `100mg`, `5mg/100mg`, `1mg/mL`, `500mg/5mL` |
| `DOSE_VALUE` | 실제 1회 복용량 값 | `1` |
| `DOSE_UNIT` | 실제 1회 복용 단위 | `정` |

- 제품 함량은 선택값입니다.
- 소수점과 복합 함량의 `/`는 값의 일부로 보존합니다.
- 제품 함량이 없거나 grounding에 실패해도 약물 행 전체를 실패시키지 않습니다.
- 사용자가 확인한 제품 함량만 확정 처방의 `medication.strength_text`로 저장합니다.
- LLM 경로와 규칙 기반 경로 모두 약품명 끝에서 식별한 제품 함량을 `MEDICATION_STRENGTH`로 분리합니다.
- `MEDICATION_NAME`에는 분리된 제품 함량을 중복해서 포함하지 않습니다.
- 제품 함량은 원문을 `raw_value`로 보존하며 현재 `normalized_value`와 `normalization_version`을 생성하지 않습니다.

## Grounding 검증

- LLM이 반환한 값은 함께 반환된 CLOVA `source_ids`를 기준으로 검증합니다.
- 존재하지 않는 token을 참조한 값은 저장하지 않습니다.
- OCR 원문에서 근거를 확인할 수 없는 값은 확정값으로 저장하지 않습니다.
- 공백으로 분리된 token의 결합, 복용 조건의 나열 구분자 차이 및 날짜 구분자 차이는 허용합니다.
- 약물명 grounding 실패는 약제 행 식별 안전을 위해 OCR 구조화 전체 실패로 처리합니다.
- grounding 실패는 필드 종류에 따라 다음과 같이 처리합니다.
  - `PRESCRIBED_DATE`, `DOSE_VALUE`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`: 사용자 입력용 빈 검수 필드
  - `MEDICATION_STRENGTH`, `DOSE_UNIT`, `TIMING`: 선택값이지만 검수 편의를 위한 빈 검수 필드
- 빈 검수 필드의 `raw_value`, `normalized_value`, `normalization_version`, `confidence_score`는 모두 `null`입니다.

현재 validator는 `source_ids`의 존재 여부와 OCR 원문 근거를 필드별 기준으로 검증합니다.

- `DOSE_VALUE`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`는 더 큰 숫자의 일부가 아닌 완전한 숫자 경계로 검증합니다.
- `FREQUENCY_PER_DAY`는 `회`, `번` 문맥의 숫자만 근거로 인정합니다.
- CLOVA가 숫자와 단위를 별도 token으로 반환한 경우, 횟수·기간 필드는 숫자와 의미 단위 token을 모두 `source_ids`로 참조해야 합니다.
- 단독 숫자 token만으로는 횟수와 기간 문맥을 구분할 수 없으므로 `FREQUENCY_PER_DAY`, `DURATION_DAYS`의 근거로 인정하지 않습니다.
- `DURATION_DAYS`는 `N일`, `N일분`, `N일간`, `N days`처럼 실제 기간 문맥의 숫자만 인정하며, `1일 N회`의 `1일`은 기간 근거로 인정하지 않습니다.
- `MEDICATION_NAME`은 OCR 약품명 전체와 일치해야 합니다.
- 하나의 OCR token에 약품명과 제품 함량이 함께 있는 경우에는 약품명 뒤에 유효한 제품 함량만 남는 것을 허용합니다.
- 공백으로 분리된 OCR token 결합과 필드별로 허용된 표기 차이만 인정합니다.

### 처방일 라벨 판별

- 규칙 기반 경로와 LLM 경로는 동일한 처방일 라벨 판별 함수를 사용합니다.
- 날짜와 같은 OCR 박스에 포함된 라벨 또는 제한된 좌표 범위의 왼쪽·위쪽 라벨만 연결합니다.
- `교부일자`를 우선하며, `발행일자`와 `처방일자`도 처방일 근거로 인정합니다.
- `생년월일`, `생일`, `주민등록번호`, `주민번호`에 연결된 날짜는 처방일로 저장하지 않습니다.
- LLM 경로는 라벨이 없거나 선호·제외 라벨이 충돌하면 날짜를 확정하지 않고 빈 `PRESCRIBED_DATE` 검수 필드를 생성합니다.
- 규칙 기반 경로는 #353의 기존 계약대로 선호 라벨이 없으면 제외되지 않은 첫 유효 후보를 유지합니다. 두 경로는 라벨 종류와 좌표 연결 기준을 공유하며, LLM 경로에는 추가로 fail-closed 정책을 적용합니다.
- LLM이 반환한 날짜가 OCR 원문에 존재하더라도 선호 처방일 라벨 근거가 없으면 저장하지 않습니다.
- 날짜 표기 정규화는 두 경로 모두 `date-rule-v1`을 사용합니다.
- 정확 라벨이 일치하지 않으면 NFKC 정규화된 한글 라벨 token 전체를 승인 목록과 비교합니다.
- 세 글자 이상인 승인 라벨은 한 글자 삽입·삭제·치환까지만 허용합니다.
- `생일`처럼 두 글자인 라벨은 유사 매칭하지 않고 정확 일치만 허용합니다.
- 유사 매칭 결과가 선호·제외 라벨 양쪽과 충돌하면 의미를 추정하지 않고 빈 검수 필드로 처리합니다.
- 이 규칙은 승인된 처방일·생년월일 라벨 목록에만 적용하며 일반 OCR 문자열 교정이나 라벨 사전 확장이 아닙니다.

### 약제 행 인접성 검증

- 각 약품명의 `source_ids`가 참조하는 OCR token 좌표를 해당 약제 행의 anchor로 사용합니다.
- 약제별 선택 필드는 현재 약제 anchor에 가장 가깝고, token 높이 기준 허용 거리 안에 있는 경우에만 저장합니다.
- 다른 약제 행이 더 가깝거나 같은 거리인 token은 현재 약제의 근거로 인정하지 않습니다.
- 하나의 필드가 여러 약제 행의 token을 함께 참조하면 grounding 실패로 처리합니다.
- 동일한 약품명 OCR token을 둘 이상의 약제에서 공유할 수 없습니다.
- 약품명은 OCR 줄바꿈을 고려하여 허용된 인접 행 결합을 지원하지만, 허용 거리를 넘는 행의 token 결합은 거부합니다.
- 일반 약제 필드는 token 높이 대비 세로 중심점 거리 `0.75` 이하를 같은 행으로 인정합니다.
- 연속 약품명 행은 token 높이 대비 세로 중심점 간격 `1.5` 이하를 허용합니다.

### 적용 경로

이 grounding 검증은 현재 CLOVA General OCR token을 OpenAI Structured Outputs로
변환한 LLM 구조화 결과에만 적용합니다.

규칙 기반 경로는 별도의 `PrescriptionOcrStructurer`를 사용하며
`validate_and_convert_draft()`를 호출하지 않습니다.

CLOVA Template OCR 전용 변환기는 아직 구현되지 않았습니다.
Template OCR 적용과 기존 `RecognizedField` 계약으로의 변환은
후속 구현 Issue 및 PR에서 처리합니다.

## 추출 근거 위치

각 `RecognizedField`는 그 값의 근거가 된 OCR token들을 감싸는 최소 외접 사각형을
`source_location`으로 함께 보존한다(#809, REQ-OCR-014).

- 좌표계는 OCR Provider에 입력된 이미지의 픽셀 기준이다. `x`·`y`는 사각형의 좌상단
  모서리이며, 화면 표시 배율 보정은 소비자 책임이다.
- 규칙 기반 경로는 각 필드가 실제로 사용한 근거 token 목록(`name_fields`, `dose_fields` 등)의
  상자 합집합을 사용한다. 값이 여러 token으로 쪼개진 경우 전부를 감싸는 사각형을 만든다.
- token이 좌표를 제공하지 않으면(`width` 또는 `height`가 0) `source_location`은 `null`이다.
  빈 검수 필드와 사용자 수동 입력 필드도 `null`이다.
- `page`는 현재 인식 응답의 첫 페이지만 사용하므로 항상 `1`이다. 다중 페이지 인식은 후속 범위다.
- 근거 위치는 원본 대조를 돕는 UI·provenance 정보다. 좌표가 있다는 이유로 OCR 값의 정확성을
  자동 승인하거나 확정값 판단에 사용하지 않는다.
- #809 정규화 이미지 계약에 따라 신규 JPEG/PNG는 EXIF 정규화본을 OCR 입력과 검수 표시의 공통 기준으로 사용한다. 정규화본이 없는 기존 문서는 강조 대상에서 제외한다. 자세한 응답/파일 계약은 [정규화 이미지](ocr-normalized-image.md)를 따른다.

## medication_index

- `0`은 처방일자처럼 특정 약품에 속하지 않는 문서 공통 필드다.
- `1` 이상은 처방전 표에서 위에서 아래 순서로 식별한 약품 행이다.
- 동일한 `medication_index`의 필드는 동일한 약품 행에서 추출돼야 한다.
- 서로 다른 물리적 행의 값을 임의로 하나의 약품에 연결하지 않는다.
- 연속 약품명으로 판정된 행만 직전 약품과 동일한 index를 사용한다.

## 부분 인식

- 약품명과 일부 필드만 인식된 경우에도 약품 행을 삭제하지 않는다.
- 두 경로 모두 식별한 약품 행의 `MEDICATION_STRENGTH`, `DOSE_VALUE`, `DOSE_UNIT`, `FREQUENCY_PER_DAY`, `DURATION_DAYS`, `TIMING` 중 누락된 필드를 빈 검수 필드로 생성합니다.
- LLM의 값 누락과 grounding 실패에 동일한 기준을 적용합니다. 규칙 경로의 dose 인식 실패 시 용량 값과 단위를 함께 보충합니다.
- `MEDICATION_NAME`은 빈 필드로 만들지 않습니다. 기존 약품 행 탐지·약품명 검증을 통과한 행에만 보충하고, 안내문·헤더·미확인 token으로 새 약품 행을 만들지 않습니다.
- 기존 인식값과 정규화 metadata는 유지하고 같은 `(medication_index, field_type)`을 중복 생성하지 않습니다. 보충 대상은 위 나열 순서로 순회하며 기존 인식 필드의 상대 순서를 유지합니다.
- `PRESCRIBED_DATE`는 index 0의 별도 정책입니다. #353 리뷰 반영 개정안에서는 규칙 경로도 날짜가 없거나 제외·상충으로 선택하지 못하면 metadata 네 개가 null인 빈 검수 필드 하나를 생성합니다. 기존 저장·조회·수정 API를 사용하며 날짜 필수 검증은 유지합니다. LLM의 기존 빈 처방일 처리는 변경하지 않습니다.
- 규칙 경로의 분리 라벨 연결 범위에 처방일 계열과 생년월일 계열이 함께 있으면 거리만으로 날짜 의미를 정하지 않고 수동 검수합니다. 같은 박스의 명시적 라벨은 우선 적용합니다. 이 개정안은 #353 코드·회귀와 함께 담당 리뷰를 받으며 병합 전 배포 완료를 의미하지 않습니다.
- 이 절이 빈 검수 필드 생성의 정본입니다. 저장 계층(`ai_worker/adapters/sqlalchemy_ocr_result_store.py`)은 회귀 방지를 위해 누락된 `PRESCRIBED_DATE`와 이미 감지된 약품 행의 `DOSE_VALUE`·`FREQUENCY_PER_DAY`·`DURATION_DAYS`를 방어적으로 보충합니다(#294). 구조화 계층이 만든 빈 처방일도 기존 행으로 취급하여 중복 생성하거나 덮어쓰지 않습니다. `MEDICATION_NAME`을 빈 필드로 만들지 않는 규칙은 저장 계층에도 동일하게 적용됩니다. 상세: [Decision: 저장 계층 필드 방어 범위](../../governance/decisions/2026-09-08-ocr-storage-layer-field-defense-294.md)
- OCR 원문이 있는 필드는 `raw_value`로 보존합니다.
- `I정`, `I회`처럼 숫자 오인식이 의심되더라도 자동으로 `1`로 확정하지 않는다.
- 모든 추출 필드는 기본적으로 `UNCONFIRMED` 상태다.
- 최종 처방 확정에는 사용자가 확인한 `confirmed_value`만 사용한다.

## 빈 검수 필드 저장·입력

- 빈 필드의 네 metadata는 모두 null이며 초기 `confirmed_value`·`confirmed_at`도 null입니다.
- 기존 결과 저장 transaction으로 빈 행을 저장하고 조회 응답의 `field_id`를 기존 `PATCH /api/v1/extracted-fields/{field_id}`에 사용합니다. 원문·정규화값을 사용자 입력으로 덮어쓰지 않습니다.
- 함량·단위·TIMING만 기존대로 null 확정을 허용합니다. 용량 값·횟수·기간의 빈 필드 생성은 null 확정 허용을 의미하지 않습니다.
- 소유권·Job 상태·확정 처방 수정 차단과 `uq_extracted_field_identity`·confirmation CHECK를 유지합니다.
- 신규 route·DTO·DB 컬럼·migration은 없습니다. 새로 구조화하는 결과에 적용하며 기존 결과 자동 backfill·강제 재실행·이미 확정한 처방 변경은 하지 않습니다.
- DOC-03은 기존 field_id 기반 편집을 사용합니다. 실제 화면 소비 확인은 담당 리뷰에 포함합니다.

## 미확인 후보

현재 구현은 약품명과 일부 구조적 근거를 확인할 수 있는 행을
`UNCONFIRMED` 추출 필드로 유지한다.

`I정`, `I회`처럼 숫자 오인식이 의심되는 값은 자동 교정하지 않고
OCR 원문을 `raw_value`로 보존한다.

다만 구조화 규칙으로 필드 종류를 결정할 수 없는 원문과 제외된 행의
좌표를 별도 후보로 DB에 저장하고 OCR 조회 API에서 반환하는 기능은
현재 지원하지 않는다.

이 기능은 후속 작업에서 다음 항목을 포함하여 구현한다.

- OCR 원문과 confidence
- 중심 X·Y 좌표와 글자 높이
- 연결 가능한 약품 행 번호
- 후보 필드 종류와 미확인 사유
- 사용자 검토 상태
- 확인된 후보의 `ExtractedField` 전환

미확인 후보는 사용자 확인 전까지 자동 처방 확정이나 의약품 동일성
판단에 사용하지 않는다.

## 약품 행 판정

약품 행은 다음 근거를 함께 사용한다.

- 인식된 처방전 표 내부에 위치하는지
- 약품명 열에 위치하는지
- 정, 캡슐, 시럽, 연고, 주사액 등의 제형이 있는지
- mg, g, mL, % 등의 함량 표기가 있는지
- 투여량, 횟수, 기간 또는 복용 시점이 열 위치와 일치하는지

안내문 제외는 특정 문구만으로 결정하지 않는다. 표 위치와 약품명
근거가 부족한 일반 문장은 약품 행으로 생성하지 않는다.

## 여러 줄 약품명

- 직전 약품명과 수직 간격이 가까워야 한다.
- 연속 행의 값이 약품명 열에만 위치해야 한다.
- `90연질캡슐 1000mg`처럼 포장·제형·함량 형태를 만족해야 한다.
- `1정 복용`, `1정 드세요` 같은 행동 지시문은 병합하지 않는다.

## 제외된 행

- 안내문으로 판정된 행은 `ExtractedField`로 저장하지 않는다.
- 제외된 행의 감사·평가가 필요하면 원문, 좌표, 제외 사유를
  저장하는 별도 후보 행 모델을 도입해야 한다.
- 제외 행의 원문이 최종 처방 데이터로 자동 유입돼서는 안 된다.

## 평가 기준

CLOVA fixture 평가는 최소 다음 실패 유형을 포함한다.

1. 정상 약품 행 누락
2. 안내문을 약품으로 인식한 오탐
3. 한 약품의 필드가 다른 약품 index에 연결된 행 연결 오류
4. 명칭 헤더 누락
5. 좌우 이동 및 여백 크롭
6. 여러 줄 약품명과 안내문 병합 오류
7. 숫자 1의 `I`, `l`, `|` 오인식

## OpenAI Vision OCR 경로 (`OCR_PROVIDER=openai_vision`)

2026-12-30 Phase A 비교([비교 결과](../../designs/ocr/ocr-engine-4way-comparison-results.md))에서 Human Owner가 `GPT Vision (gpt-4o)`를 선정했고, Phase B(`feat/ocr-engine-replacement`)에서 `packages/ocr_runtime/openai_vision_engine.py`를 추가했다.

- **기본값 및 활성화 경계**:
  - `Config` 코드 기본값(Backend·Worker·`infra/docker/docker-compose.prod.yml`)은 기존 호환성과 외부 전송 안전을 위해 `OCR_PROVIDER=clova`를 유지한다.
  - 로컬 개발 템플릿(`envs/example.local.env`)은 `OCR_PROVIDER=openai_vision`, `OCR_VISION_MODEL=gpt-4o`, `OCR_VISION_TIMEOUT_SECONDS=30`으로 설정한다.
  - `ENV != local`에서 `OCR_PROVIDER=openai_vision`을 켜려면 `OCR_CONSENT_POLICY_VERSION`과 `OPENAI_API_KEY`(placeholder 제외)가 필수다.
- **동의 게이트 및 `store=False` 요청**:
  - Worker `create_configured_ocr_engine` / `create_clova_ocr_provider`는 `OCR_PROVIDER=openai_vision`일 때 `OcrConsentGate`가 없으면 fail-closed로 차단한다(현행 업로드 API `POST /api/v1/documents/{id}/ocr-jobs`는 비동기 Worker 경로만 사용한다). Backend `get_ocr_engine`은 현재 동기 호출에 연결되지 않은 DI 경계다.
  - OpenAI `chat.completions.create` 호출은 `store=False`, `temperature=0`, `max_retries=0`, `asyncio.timeout(request_timeout)`로 실행한다. `store=False`는 응답 저장 방지를 요청하는 옵션이며, Provider의 남용 방지 로그 등 최종 보존 조건은 승인된 데이터 처리 정책을 따른다. 이미지 자체에는 환자 식별자가 포함될 수 있고 프롬프트는 출력 항목만 제한하므로 실제 사용자 배포 전 동의 문구와 비식별·크롭 정책을 별도로 확정한다.
  - 관측(`ProviderCallDescriptor`)은 기존 계약 호환을 위해 `Provider.OPENAI` + `ProviderOperation.OCR_STRUCTURING` + `prompt_version="ocr-vision-prompt-v1"`을 사용한다.
- **입력·출력·필드 계약**:
  - 지원 형식은 `image/png`·`image/jpeg`이며 파일 크기 상한은 `20 MiB`다. `application/pdf`는 `OcrProcessingError`로 명시적 실패 처리한다.
  - `MEDICATION_NAME`과 `MEDICATION_STRENGTH`는 기존 `PrescriptionOcrStructurer._split_medication_name_and_strength`로 중복 없이 분리하며, `MEDICATION_STRENGTH`는 원문 `raw_value`만 보존하고 `normalized_value`·`normalization_version`은 `null`이다.
  - `PRESCRIBED_DATE`는 `normalize_prescribed_date_text`로 검증해 유효 시 `normalization_version="date-rule-v1"`을 기록하고, 무효·2000년 미만 날짜는 `null`로 비운다.
  - `medication_name`이 `null`이어도 다른 복약 필드가 읽히면 행을 버리지 않고 `MEDICATION_NAME` `raw_value=null`로 보존해 사용자 필수 검수 대상으로 남긴다.
  - 응답 JSON의 `medications` 누락·비리스트·비객체 행·중첩 필드는 `OcrProcessingError`로 거부한다.
  - `source_location`과 `confidence_score`는 모두 `null`, `engine_name="OPENAI_VISION"`, `llm_processing="APPLIED"`로 기록한다.
