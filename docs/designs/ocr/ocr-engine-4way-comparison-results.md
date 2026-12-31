# OCR 엔진 4종(+ `gpt-4o-mini`) 제로샷 공정 비교 결과

- **기준 브랜치 / 리비전**: `feat/ocr-engine-replacement` (base `develop` `c95be2c`)
- **평가 일시**: 2026-12-29 ~ 2026-12-30 (KST)
- **실행 환경**: Apple Silicon (`arm64`), 통합 메모리 `16 GB`, 합성 처방전 평가셋 6건 (`tests/fixtures/ocr/evaluation/`)
- **비교 하네스**: [ocr_engine_benchmark.py](../../../apps/ai_worker/tasks/evaluation/ocr_engine_benchmark.py) · [단위 테스트](../../../apps/ai_worker/tests/ocr/test_ocr_engine_benchmark.py)
- **원본 수치(로컬 Git 제외)**: `evals/results/ocr-4way/summary.json`, `evals/results/ocr-4way/summary.csv`
- **기존 기준선**: [ocr_engine_comparison.md](../../../tests/evals/ocr/ocr_engine_comparison.md) · [ocr_metrics.json](../../../tests/evals/ocr/ocr_metrics.json)

> **최종 선정 및 구현 상태**: Human Owner가 **`GPT Vision (gpt-4o)`**를 최종 선정했습니다(2026-12-30). 이에 따라 Phase B(`feat/ocr-engine-replacement`)에서 `packages/ocr_runtime/openai_vision_engine.py`(`store=False`, `OcrConsentGate` 필수, PNG/JPEG)를 추가했고, 기존 회귀 및 미설정 운영 환경의 의도치 않은 외부 전송을 막기 위해 코드·운영 기본값은 `OCR_PROVIDER=clova` 폴백을 유지하고 로컬 템플릿(`envs/example.local.env`)에서 `OCR_PROVIDER=openai_vision`을 활성화했습니다. 실험으로 남아 있던 로컬 모델·패키지 캐시(`~/.cache/huggingface/hub/blobs`, `xet`, `~/.cache/uv`)는 삭제했습니다.

---

## 1. 한눈에 보는 결론 및 비교 흐름

합성 처방전 PNG 5건(정답 필드 95개, 약품 행 15개) 제로샷 비교에서 **`GPT Vision (gpt-4o)`**가 재현율 **`98.9%`**, 정밀도 **`98.9%`**, 약품 행 완전일치율 **`93.3%`**, **숫자 오인식 `0건`**, **허위 행 `0건`**, **`p50 2.98초`**, 장당 **`\$0.006`**으로 종합 1위를 기록했습니다. 외부 전송이 없는 로컬 3종 중에서는 **`Surya OCR 0.17.1`**이 재현율 **`74.7%`**, 정밀도 **`97.3%`**, 행 완전일치율 **`40.0%`**, **숫자 오인식 `0건`**으로 가장 우수했습니다.

```mermaid
flowchart LR
    I["합성 처방전 6건<br/>PNG 5 (95필드) + JPG 1 (13필드)"] --> C["좌표형 로컬 OCR 2종<br/>RapidOCR PP-OCRv5 · Surya 0.17.1"]
    I --> V["VLM 제로샷 JSON 3종<br/>Qwen2.5-VL-3B · gpt-4o · gpt-4o-mini"]
    C --> S["정본 PrescriptionOcrStructurer<br/>(MEDICATION_NAME + STRENGTH 결합)"]
    S --> E["공통 채점기 (제로샷)<br/>재현율 · 정밀도 · 행 일치 · 숫자 오인식 · 허위 행"]
    V --> E
    E --> D["Human Owner 최종 1종 선정<br/>(Phase B 교체 · CLOVA 폴백 유지)"]
```

- **추천 1순위 — `GPT Vision (gpt-4o)`**: 정확도·행 완전일치·속도·기울기/손상 대응력에서 압도적이며 `gpt-4o-mini`보다 빠르고 비용 차이도 거의 없습니다(`\$0.0060` vs `\$0.0057`/장). 단, **외부 OpenAI 전송**이 발생하므로 Phase B에서 `OcrConsentGate` 필수 통과가 전제입니다.
- **추천 2순위 (완전 로컬·외부 전송 0건) — `Surya OCR 0.17.1`**: 오탐과 숫자 오인식이 `0건`이고 기울어진 이미지를 제외한 4건+JPG에서 매우 강합니다. 단, **`p50 14.4초`/장**, 모델·패키지 용량 약 `2.3 GB`, `skewed` 기울기 취약(`21.1%`)을 감수해야 합니다.

---

## 2. 통합 비교 표 (PNG 5건 95필드 기준 + JPG 1건 참고)

| 엔진 | 구분 | 재현율 | 정밀도 | 행 완전일치 | JPG 재현율 | 숫자 오인식 | 허위 행 | 생년월일 오탐 | `p50` / `p95` 지연 | 디스크 / RAM | 장당 비용 | 좌표 제공 | 외부 전송 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | :---: | :---: |
| **`GPT Vision (gpt-4o)`** | Phase A 실측 | **`98.9%`** (94/95) | **`98.9%`** | **`93.3%`** (14/15) | **`100.0%`** | **`0`** | **`0`** | **`0`** | **`2.98s`** / `3.53s` | `0 MB` / N/A | `\$0.00601` | 미제공 | **발생** |
| `GPT Vision (gpt-4o-mini)` | Phase A 실측 | `94.7%` (90/95) | `94.7%` | `66.7%` (10/15) | `92.3%` | `0` | `0` | `0` | `4.51s` / `5.64s` | `0 MB` / N/A | `\$0.00572` | 미제공 | **발생** |
| **`Surya OCR 0.17.1`** | Phase A 실측 | **`74.7%`** (71/95) | **`97.3%`** | **`40.0%`** (6/15) | **`100.0%`** | **`0`** | **`0`** | **`0`** | `14.44s` / `18.27s` | `2.31 GB` / `627 MB` | `\$0` | **제공** | 없음 |
| `RapidOCR (PP-OCRv5)` | Phase A 실측 | `56.8%` (54/95) | `98.2%` | `6.7%` (1/15) | `30.8%` | `0` | `0` | `0` | `5.42s` / `15.23s` | `266 MB` / `602 MB` | `\$0` | **제공** | 없음 |
| `Qwen2.5-VL-3B 4bit (MLX)` | Phase A 실측 | `53.7%` (51/95) | `59.3%` | `0.0%` (0/15) | `15.4%` | **`22`** | `0` | `0` | `16.46s` / `18.23s` | 약 `3.87 GB`* / `1.80 GB` | `\$0` | 미제공 | 없음 |
| `PaddleOCR v5 server_det` | 기존 기준선 | `85.3%` (81/95) | `92.0%` | `26.7%` (4/15) | `92.3%` | N/A | N/A | N/A | N/A | N/A | `\$0` | 제공 | 없음 |
| `CLOVA OCR` | 기존 기준선 | `68.4%` (65/95) | `69.9%` | `33.3%` (5/15) | `92.3%` | N/A | N/A | N/A | N/A | `0 MB` | API 과금 | 제공 | 발생 |
| `RapidOCR` (구 스크립트) | 기존 기준선 | `45.3%` (43/95) | `87.8%` | `6.7%` (1/15) | `61.5%` | N/A | N/A | N/A | N/A | N/A | `\$0` | 제공 | 없음 |

- *`Qwen2.5-VL-3B-Instruct-4bit` 실제 HF 다운로드는 `3.09 GB` + 임시 가상환경 `781 MB` = 약 `3.87 GB`입니다(원본 JSON의 `cache_dir_mb=5893.2`는 `blobs/`와 `snapshots/` 경로 중복 집계치).
- **초기 로드(cold-start)**: `GPT Vision 0s`, `RapidOCR 0.02s`, `Surya OCR 6.97s`, `Qwen2.5-VL-3B MLX 117.1s`(첫 모델 다운로드 포함).
- **6건 전체(108필드·17행) 집계**: `gpt-4o` `99.1%` (`107/108`, 숫자 오인식 `0`), `gpt-4o-mini` `94.4%` (`102/108`, 숫자 오인식 `0`), `Surya OCR` `77.8%` (`84/108`, 숫자 오인식 `0`), `RapidOCR` `53.7%` (`58/108`, 숫자 오인식 `0`), `Qwen2.5-VL-3B` `49.1%` (`53/108`, 숫자 오인식 `25`).

---

## 3. 이미지 6건별 재현율 / 행 완전일치 상세

| 이미지 | `gpt-4o` | `gpt-4o-mini` | `Surya OCR 0.17.1` | `RapidOCR PP-OCRv5` | `Qwen2.5-VL-3B MLX` |
| --- | :---: | :---: | :---: | :---: | :---: |
| `prescription_clean` (PNG, 13) | **`100.0%`** / `100%` | `92.3%` / `50%` | `92.3%` / `50%` | `46.2%` / `0%` | `53.8%` / `0%` |
| `prescription_long_name` (PNG, 19) | **`94.7%`** / `67%` | `89.5%` / `33%` | `84.2%` / `67%` | `78.9%` / `33%` | `42.1%` / `0%` |
| `prescription_multi_medications` (PNG, 25) | **`100.0%`** / `100%` | `96.0%` / `75%` | `84.0%` / `25%` | `68.0%` / `0%` | `52.0%` / `0%` |
| `prescription_skewed` (PNG, 19) | **`100.0%`** / `100%` | `94.7%` / `67%` | `21.1%` / `0%` | `78.9%` / `0%` | `68.4%` / `0%` |
| `prescription_damaged` (PNG, 19) | **`100.0%`** / `100%` | `100.0%` / `100%` | `94.7%` / `67%` | `5.3%` / `0%` | `52.6%` / `0%` |
| `prescription_clean_jpg` (JPG, 13) | **`100.0%`** / `100%` | `92.3%` / `50%` | **`100.0%`** / `100%` | `30.8%` / `0%` | `15.4%` / `0%` |

---

## 4. 엔진별 오류 유형 및 의료 안전 분석

1. **`GPT Vision (gpt-4o)`**:
   - 6장 108필드 중 **단 1건**만 달랐습니다(`로수바스타틴칼숨정10mg` → `로수바스타틴칼슘정10mg`). 합성 이미지 자체의 오탈자(`숨`)를 표준 표기(`슘`)로 자동 보정한 사례입니다.
   - `skewed`(기울어짐), `damaged`(구김·얼룩), 다약제, JPG 모두 **`100%`** 일치했습니다.
2. **`GPT Vision (gpt-4o-mini)`**:
   - 숫자 오인식은 `0건`이었으나, **`prescription_skewed`에서 복용 시점을 `저녁 식후` → `아침 식후`로 오독**했습니다(복약 안전상 주의 필요).
   - `detail: "high"` 기준 이미지 패치 토큰이 커져 장당 비용(`\$0.00572`)이 `gpt-4o`(`\$0.00601`)와 사실상 같고 지연(`4.51s`)도 오히려 느렸습니다.
3. **`Surya OCR 0.17.1`**:
   - 정본 `PrescriptionOcrStructurer`와 결합했을 때 **복약 안내 오탐(`extra_rows=0`), 숫자 오인식(`0`), 생년월일 오탐(`0`)이 모두 0건**이었습니다.
   - 정밀도를 깎은 2건은 모두 한글 아래아(`아침ᆞ저녁식후`, `U+119E`)를 가운뎃점(`·`, `U+00B7`)으로 정규화하지 못한 문자 코드 차이입니다.
   - 약점은 **기울어진 이미지(`prescription_skewed` `21.1%`)**와 **지연(`p50 14.4s`/장)**입니다.
   - 참고: 최신 `surya-ocr 0.24.1`은 외부 `llama-server` 바이너리와 블록 HTML 출력을 요구해 좌표 기반 정본 구조화기와 호환되지 않아 클래식 좌표 버전 `0.17.1` + `transformers==4.57.6`으로 평가했습니다.
4. **`PP-OCRv5 Korean ONNX (RapidOCR 3.10.1)`**:
   - 구 평가 스크립트(`45.3%`) 대비 정본 구조화기 결합으로 재현율이 **`56.8%` (`+11.5%p`)**, 정밀도가 **`98.2%` (`+10.4%p`)** 올랐습니다.
   - 그러나 `prescription_damaged`(`5.3%`)와 `prescription_clean_jpg`(`30.8%`)에서 열 제목·행을 크게 놓쳐 **주 엔진으로 쓰기에는 재현율이 부족**합니다.
5. **`Qwen2.5-VL-3B-Instruct 4bit (MLX)`**:
   - 3B 소형 4bit 양자화 모델이 공통 제로샷 JSON 스키마를 안정적으로 따르지 못했습니다.
   - 함량(`500mg`, `5mg`)을 `dose_value`에 넣거나 `"1정"`/`"1회"`/`"30일"`처럼 단위를 섞었고, **`damaged`·`clean_jpg`에서 `frequency_per_day`를 `2` → `1`로 실제 오독**했습니다.
   - 숫자 오인식 **22건(6장 합계 25건)**으로 의료 안전 관점에서 **채택 부적합**입니다.

---

## 5. 설계·평가 4관점 검토 (`docs/ai/workflow.md`)

| 관점 | 확인된 사실 및 위험 | Phase B 반영 권고 |
| --- | --- | --- |
| **의료 AI** | `Qwen2.5-VL-3B`는 `frequency_per_day` 실제 오독 포함 숫자 오인식 22건으로 위험하다. `gpt-4o-mini`는 기울어진 이미지에서 `저녁`→`아침` 시점 오독이 있었다. `gpt-4o`와 `Surya OCR`은 숫자 오인식 0건이다. | **`Qwen2.5-VL-3B` 제외**. 어느 엔진을 채택하더라도 기존 사용자 검수·확정 흐름을 필수로 유지하고, `gpt-4o` 채택 시 이미지 오탈자 자동 교정 여부(환자 원문 대조 표시)를 검수 안내에 명시한다. |
| **아키텍처** | `gpt-4o`는 좌표(`SourceLocation`)가 `None`이지만 Backend/Worker 계약상 허용된다. `Surya OCR 0.17.1`은 좌표를 제공하나 `torch`+가중치(`2.3 GB`)와 `14.4s` 지연이 Docker/서버 배포 부담을 높인다. | `gpt-4o` 선정 시 Frontend 검수 화면이 `source_location=None`을 정상 처리하는지 확인하고, `OCR_PROVIDER` 분기로 기존 `CLOVA OCR` 폴백을 유지한다. `Surya OCR` 선정 시 기울기 보정(deskew) 및 `U+119E` 정규화를 후속 과제로 둔다. |
| **보안 / 개인정보** | `gpt-4o`·`gpt-4o-mini`는 처방전 이미지가 외부 OpenAI 서버로 전송된다. 로컬 3종은 외부 전송이 0건이다. | `gpt-4o` 선정 시 기존 `OcrConsentGate` 목적별 동의 확인을 **강제 통과**시키고, 비동의 시 차단·안내하도록 설계한다. `PUBLIC_TRACK_F_ENABLED=false` 등 외부 공개 게이트는 닫힌 상태를 유지한다. |
| **평가 / UX** | 표본이 합성 이미지 `n=6`(PNG 5 + JPG 1)으로 작고 PDF가 빠져 있어 실제 사진·손글씨·복잡한 병원 양식 성능을 일반화할 수 없다. 또한 `gpt-4o`의 `detail: "high"`는 비용이 `gpt-4o-mini`와 비슷하지만 속도와 정확도가 모두 우위다. | 제로샷 원칙을 지켰으므로 `Surya`의 `U+119E` 정규화나 `Qwen` 프롬프트 수정으로 점수를 부풀리지 않았다. Phase B 이후 실제 배포 전에는 **PDF와 다양한 합성 양식 평가셋 확장**이 필요하다. |

---

## 6. 선정 시 참고할 트레이드오프 요약

| 선택지 | 핵심 강점 | 감수할 제약 |
| --- | --- | --- |
| **1순위: `GPT Vision (gpt-4o)`** | 재현율 `98.9%` · 행 완전일치 `93.3%` · `2.98s` · 숫자 오인식 `0` · 추가 디스크 `0 MB` · 로컬/컨테이너 이식성 최상 | 장당 약 `\$0.006` 과금, 외부 전송(`OcrConsentGate` 필수), 좌표(`SourceLocation`) 미제공 |
| **2순위: `Surya OCR 0.17.1`** | 완전 로컬(외부 전송 `0`, 비용 `\$0`), 좌표 제공, 정밀도 `97.3%`, 숫자 오인식 `0`, 손상·JPG 강함 | `p50 14.4s`/장, 디스크 약 `2.3 GB`, `skewed` 기울기 취약(`21.1%`), `transformers<5` 고정 필요 |

Human Owner 결정에 따라 **`GPT Vision (gpt-4o)`**를 로컬 기본 템플릿(`envs/example.local.env`, `OCR_PROVIDER=openai_vision`)에 반영하고, 코드·운영 기본값은 `CLOVA OCR` 폴백(`OCR_PROVIDER=clova`)을 유지했습니다(비로컬 `openai_vision` 사용 시 `OCR_CONSENT_POLICY_VERSION` 필수). 향후 실제 사용자 배포 전에는 합성 약봉투·PDF 평가셋 확장과 `OcrConsentGate` 운영 문구 확정이 필요합니다.

---

## 7. OpenAI 모델 종료(`2027-01-14`) 대응 및 대체 후보 비교

OpenAI 공식 종료 안내(`https://developers.openai.com/api/docs/deprecations`)에 따라 `gpt-4o`와 `gpt-4o-mini`는 **`2027-01-14` 종료 예정**입니다. 현재 기본 모델은 사용자 승인 전까지 `gpt-4o`를 유지하며, 전환 시 검토할 공식 대체 후보와 호환성 조건을 아래에 정리했습니다.

### 7.1 OCR Vision 대체 후보 비교 (공식 문서 기준, 미실측)

| 후보 모델 | 단가 (1M 입력 / 출력) | 컨텍스트 | Vision / JSON | `temperature=0` 호환성 | 합성 6장 실측 예상 비용 | 비고 |
| --- | --- | --- | :---: | --- | --- | --- |
| **`gpt-6-luna`** (공식 권장) | `\$0.10` / `\$0.50` (단기 ≤272k) | `1.05M` | 지원 (`chat.completions` / `responses`) | 기본 `reasoning_effort="medium"`에서는 **`temperature` 등 샘플링 파라미터 전송 금지(`400`)** — `reasoning_effort="none"` 명시 또는 `temperature` 생략 필요 | **`< \$0.002`** (6장 합계) | `gpt-4o` 대비 입력 약 25배 저렴. `stop` 미지원(현 OCR 엔진 미사용). |
| **`gpt-5.4-mini`** | `\$0.75` / `\$4.50` | `400K` | 지원 | 기본 `reasoning_effort="none"`이므로 현 `temperature=0` 페이로드와 바로 호환 | 약 `\$0.015` (6장 합계) | `gpt-5-mini`의 공식 후속 세대. 코드 변경 최소화 후보. |
| `gpt-5-mini` | 구세대 | `400K` | 지원 | 추론 계열 — `gpt-5.4-mini` 및 `gpt-6-luna`로 대체됨 | 참고 제외 | 신규 채택 비권장. |
| `gpt-4o` (현행 기준선) | `\$2.50` / `\$10.00` | `128K` | 지원 | 호환 (`temperature=0`) | 실측 `\$0.036` (6장) | `2027-01-14` 종료 예정. |

### 7.2 현행 OCR 구현의 전환 전 확인 사항

- **설정 검증**: Backend(`apps/backend/app/core/config.py`)·Worker(`apps/ai_worker/core/config.py`)의 `OCR_VISION_MODEL`은 비어 있지 않은 임의 문자열을 허용하므로 모델명 교체 자체는 환경변수로 가능합니다.
- **요청 페이로드 호환성**: `packages/ocr_runtime/openai_vision_engine.py`의 `_invoke_openai()`는 현재 `temperature=0`을 항상 전송합니다. `gpt-6-luna`로 실측·전환할 때는 `reasoning_effort="none"`을 함께 전달하거나 추론 모델에서 `temperature`를 생략하도록 분기를 추가해야 `400 Bad Request`를 피할 수 있습니다.
- **보안·오류 경로**: `store=False`, `response_format={"type": "json_object"}`, `image_url`(`detail="high"`), `OcrConsentGate` 필수 통과, `400`→`OcrProcessingError` 매핑은 오프라인 mock 테스트로 검증했습니다.

### 7.3 OCR 외 Guide·Chat·Reranker 모델 의존성 목록 (별도 후속 작업)

이번 PR에서는 OCR과 무관한 런타임 코드는 수정하지 않고, `2027-01-14` 이전 별도 후속 작업으로 분리합니다.

| 영역 | 파일 | 설정 / 상수 | 현재 값 | 전환 시 주의사항 |
| --- | --- | --- | --- | --- |
| Guide · Chat | `apps/backend/app/core/config.py` | `OPENAI_MODEL` | `gpt-4o` | **`validate_openai_model`이 `"gpt-4o"` 외 값을 `ValueError`로 차단** — 검증 로직 수정 및 평가 재실측 필요 |
| Chat RAG Reranker | `apps/backend/app/core/config.py`, `apps/backend/app/core/chat_citation_reranker.py` | `CHAT_CITATION_RAG_RERANK_MODEL`, `DEFAULT_LLM_RERANK_MODEL` | `gpt-4o-mini` | Structured JSON 리랭킹 호환성 확인 필요 |
| OCR 텍스트 구조화 (옵션) | `apps/backend/app/core/config.py`, `apps/ai_worker/core/config.py` | `OCR_STRUCTURE_MODEL` | `gpt-4o-mini` | `OCR_STRUCTURE_LLM_ENABLED=true` 경로 전용 |
| 평가 스크립트 | `apps/ai_worker/tasks/evaluation/ocr_engine_benchmark.py`, `citation_judge_compare.py` | 단가 표, `--model choices`, `DEFAULT_OPENAI_MODEL` | `gpt-4o`, `gpt-4o-mini` | `gpt-6-luna` 단가·선택지 추가 필요 |
| 배포·환경 템플릿 | `envs/example.local.env`, `envs/example.prod.env`, `infra/docker/docker-compose.prod.yml` | `OPENAI_MODEL`, `OCR_VISION_MODEL`, `OCR_STRUCTURE_MODEL` | `gpt-4o`, `gpt-4o-mini` | 승인된 기본 모델 전환 시 일괄 갱신 |
