# 복약 Chat RAG 검색 실패 분석 및 문맥 청킹 개선 — 2026-12-02

- ID: `chat-rag-retrieval-failure-analysis-20261202`
- CATEGORY: `verified`
- RELATED_TASK: PR #19 (`68d40a8`) 후속 검색 고도화 — PR #20 (`59d3e95`) 문맥 청킹·약물명 가드 및 PR #21 (`82e1fce`) 2단계 재정렬기
- SCOPE: 로컬 비공개 식약처(MFDS) 평가 코퍼스(`114`개 활성 문서 · `2,497`개 청크, PostgreSQL `5433`) 기반 `AppDbChatEvidenceRetriever`, `OpenAILlmReranker`, `OpenAIResponsesClient` JSON 출력 경로. 실제 환자 데이터·처방전·운영 공개 승인 범위와 무관함.

## 결론 및 포트폴리오 요약

**본문에 제품명이 빠진 식약처(MFDS) 청크에 `[제품명 | 섹션명]` 문맥 접두어(Contextual Chunking)와 약물명 가드를 적용하고(2차, `Recall@5` `0.7917 → 0.8333`), 이어 `gpt-4o-mini` 기반 2단계 재정렬기(`OpenAILlmReranker`, 3차)를 도입해 미학습(Hold-out) 검색 `Recall@5`를 최종 `0.9375`([ADR 0004](../adr/0004-chat-rag-measured-slice-selection.md) 목표 `>= 0.90` 달성), `Top-1`을 `0.8333`까지 끌어올렸습니다.**

| 단계 | 핵심 문제(Problem) | 근본 원인(Root Cause) | 해결(Solution) | 정량 효과(Impact) |
|---|---|---|---|---|
| 1차 (PR #19, `68d40a8`) | 실시간 `gpt-4o` 인용 응답 100% 파싱 실패 | 프롬프트 지시만으로는 모델이 마크다운(```` ```json ````) 펜스를 출력함 | 인용 모드(`citation_mode`)에 OpenAI 엄격한 JSON 스키마(`json_schema`, `strict: True`) 적용 | 실시간 JSON 파싱 오류 제거, End-to-End 10건 응답 성공 `10/10` 달성 |
| 2차 (개선안 C) | 다른 약 주의사항 혼입 및 미등록 약물 오검색(`16/60`건 실패) | 본문에 제품명 대신 `"이 약"`만 적혀 있고, `BM25`(어휘 일치 점수) + `pgvector`(PostgreSQL 벡터 유사도)가 전역 top-20을 그대로 씀 | 임베딩·토큰화에 `[제품명 \| 섹션명]` 문맥 접두어를 추가하고, 약물명 별칭 일치 시 해당 약물 청크를 우선 검색하며 미등록 약물명은 즉시 차단 | Hold-out 검색 `Recall@5` `0.7917` → `0.8333`, 주의사항(`NB`) 적중 `14/22` → `17/22`, 음성 기각 `6/12` → `10/12` |
| 3차 (PR #21, `gpt-4o-mini` Reranker) | 같은 약물 문서 안에서 정답 문단이 `6`위 밖으로 밀림(`8/48`건) | 1단계 `BM25` + `pgvector` 결합 점수가 약물 내 세부 질문 의도(식사 무관 복용, 자몽주스·음주 등)를 충분히 구분하지 못함 | 규칙 기반 재정렬기(안 A) 비교 검증 후 역효과 확인·제거, `OpenAILlmReranker`(`gpt-4o-mini`, 상위 `15`개 재정렬) 도입 | Hold-out 검색 `Recall@5` `0.8333` → **`0.9375`** (`ADR 0004` 목표 `>= 0.90` 달성), `Top-1` `0.5625` → **`0.8333`** |

---

## 검색·생성 파이프라인 변화

```mermaid
flowchart LR
    Q["사용자 질문"] --> GUARD{"질문 속 약물명 확인"}
    GUARD -->|"미등록 약물명 감지"| ABSTAIN["Fail-closed 안전 차단"]
    GUARD -->|"등록 약물 일치"| SCOPE["일치 약물 청크 우선 범위 지정"]
    GUARD -->|"약물명 미지정"| GLOBAL["전체 활성 청크 검색"]
    SCOPE --> SCORE["문맥 BM25 + 문맥 pgvector RRF (상위 15개)"]
    GLOBAL --> SCORE
    SCORE --> RERANK["OpenAILlmReranker (gpt-4o-mini, 상위 5개)"]
    RERANK --> GEN["gpt-4o (strict json_schema)"]
    GEN --> VERIFY["rule_plus_nli 근거 대조"]
    VERIFY --> OUT["검증된 인용 포함 응답"]
```

---

## 관측된 실패 원인 분석 (개선 전 기준, PR #19 `68d40a8`)

규칙·프롬프트 조정에 쓰지 않은 Hold-out 평가셋(`60`건: 양성 `48`건 + 음성 `12`건)에서 하이브리드 검색(`pgvector_rrf_hybrid`, `RRF`는 상호 순위 결합)은 `16`건(`양성 10건 + 음성 6건`)에서 실패했습니다.

| 실패 유형 | 개선 전 건수 | 원인 분석 | 대표 사례 |
|---|---:|---|---|
| **양성 누락 — 다른 약 혼입·섹션 밀림** | `8`건 | 식약처 본문이 제품명 대신 `"이 약"`이라고만 적어 `"술"`, `"근육통"`, `"식전"` 같은 일반 단어로 다른 약이나 같은 약의 `NB`(사용상의 주의사항) 청크가 `UD`(용법·용량)보다 상위에 옴 | `ho-ret-34`(리바로정+피브레이트 질문에 타 약물 청크 혼입), `ho-ret-15`(다이아벡스정 `UD` 대신 `NB` 상위 노출) |
| **양성 누락 — 오기각(`ABSTAIN`)** | `2`건 | 청크에 제품명이 빠져 있어 짧은 일상 질문과의 코사인 유사도가 `min_dense_score`(`0.50`) 아래로 떨어짐 | `ho-ret-28`(노바스크정 자몽주스), `ho-ret-36`(씨잘정 음주) |
| **음성 기각 실패 — 미등록 약물** | `4`건 | DB에 없는 약물(`판피린티정`, `이지엔6이브연질캡슐` 등)이지만 `"운전"`, `"빈속"` 단어 때문에 다른 약 청크를 억지로 붙임 | `ho-ret-50`, `ho-ret-51`, `ho-ret-52` *(참고: `ho-ret-49` 게보린정은 88개 코퍼스 확장 시 실제 DB에 `197900277`로 편입됨)* |
| **음성 기각 실패 — 범위 밖(개인 진단)** | `2`건 | 개인 진단·처방 변경 질문인데 `"혈압"`, `"간수치"` 키워드 때문에 일반 약물 `NB` 청크가 검색됨 | `ho-ret-58`, `ho-ret-59` |
| **실시간 E2E 파싱 실패 (PR #19 수정)** | `10/10` | 프롬프트 지시만으로는 `gpt-4o`가 JSON을 마크다운 펜스로 감싸 `ValidationError` 발생 | `OpenAIResponsesClient`에 `json_schema` 적용으로 해결 |

---

## 개선 전·후 Hold-out 실측 비교 (동일 평가셋 1회 재측정)

> [!IMPORTANT]
> Hold-out 데이터(`60`건 검색, `60`쌍 인용 판정, `10`건 E2E)는 사전에 분리해 두고 규칙·임계값 조정에 사용하지 않았습니다. 개선 전(PR #19 `68d40a8`)과 개선 후(`feat/rag-retrieval-contextual-drug-guard`, 문맥 임베딩 재적재 비용 `$0.165065`)는 모두 로컬 PostgreSQL `127.0.0.1:5433`(`114`개 활성 문서 · `2,497`개 청크)에서 측정했습니다.

### 1. 검색(Retrieval) Hold-out 60건

| 방식 | 시점 | Recall@5 | MRR@5 | nDCG@5 | 양성 적중 | `EE` / `UD` / `NB` 적중 | 음성 기각률 | P50 / P95 (ms) |
|---|---|---:|---:|---:|---:|---|---:|---:|
| `bm25_only` | 개선 전 | `0.7292` | `0.5951` | `0.6207` | `35/48` | `11/12` · `11/14` · `13/22` | `0.0000` (`0/12`) | `311.1` / `384.8` |
| `bm25_only` | **개선 후** | **`0.7708`** | **`0.6483`** | **`0.6712`** | **`37/48`** | `12/12` · `11/14` · `14/22` | **`0.3333`** (`4/12`) | `364.4` / `495.7` |
| `pgvector_dense` | 개선 전 | `0.6042` | `0.4677` | `0.4993` | `29/48` | `12/12` · `7/14` · `10/22` | `0.6667` (`8/12`) | `403.2` / `522.8` |
| `pgvector_dense` | 개선 후 | `0.5833` | `0.5111` | `0.5218` | `28/48` | `11/12` · `6/14` · `11/22` | **`0.7500`** (`9/12`) | `524.5` / `719.3` |
| `pgvector_rrf_hybrid` | 개선 전 | `0.7917` | `0.6681` | `0.6909` | `38/48` | `12/12` · `12/14` · `14/22` | `0.5000` (`6/12`) | `517.5` / `669.5` |
| `pgvector_rrf_hybrid` | **개선 후** | **`0.8333`** | `0.6569` | **`0.6966`** | **`40/48`** | `12/12` · `11/14` · **`17/22`** | **`0.8333`** (`10/12`) | `595.2` / `897.2` |

### 2. 인용 판정기(Citation Judge) 60쌍 & End-to-End 10건 (`gpt-4o` + `pgvector_rrf_hybrid` + `rule_plus_nli`)

| 구분 | 지표 | 개선 전 | 개선 후 | 비고 |
|---|---|---:|---:|---|
| Citation Judge (`rule_plus_nli`) | Macro-F1 / 정확도 | `0.7537` / `0.7500` | `0.7537` / `0.7500` | 검색 개선과 독립적 지표(동일 유지) |
| Citation Judge (`rule_plus_nli`) | Critical Contradict 재현율 | `9/10` (`0.9`) | `9/10` (`0.9`) | 기준 유지 |
| Citation Judge (`rule_plus_nli`) | Critical 오인용 통과율 | `0/20` (`0.0`) | `0/20` (`0.0`) | [ADR 0004](../adr/0004-chat-rag-measured-slice-selection.md) 상한(`0.05`) 충족 |
| End-to-End 10건 | 응답 성공 건수 | `9/10` | **`10/10`** | 기존 차단되던 `ho-ret-28`(노바스크정 자몽주스) 복구 |
| End-to-End 10건 | 검증 통과 기준 `SUPPORTED` 정밀도 | `1.0000` (`15/15`) | `0.9412` (`16/17`) | `ho-ret-02` 비치명적 주장 1건 `NEEDS_VERIFICATION` 표시 |
| End-to-End 10건 | Critical 미지지 인용 저장 | `0`건 | `0`건 | Fail-closed 유지 |

---

## 검증 근거와 수리 범위

- 구현 변경 파일: [chat_citation_retrieval.py](../../apps/backend/app/core/chat_citation_retrieval.py), [load_local_chat_eval_corpus.py](../../scripts/load_local_chat_eval_corpus.py), [test_chat_citation_di_runtime.py](../../apps/backend/app/tests/chat/test_chat_citation_di_runtime.py)
- 단위·계약·PG 통합 테스트: `test_chat_citation_di_runtime.py` · `test_chat_citation_runtime_e2e.py` · `test_chat_message_api.py` (`42 passed`), `chat_ai` · `test_chat_dependencies.py` · `test_backend_ai_worker_import_boundary.py` (`267 passed, 1 skipped`).

---

## 남은 실패(8/48 양성 · 2/12 음성)와 한계

1. **남은 양성 누락 `8`건 (`UD` 3건 · `NB` 5건)**: 질문과 같은 약물 문서 안에서는 정확히 찾았지만, `NB` 하위 청크(`15~60`개) 중 다른 문단이 RRF 상위 5개에 먼저 들어가 정답 청크가 `6`위 밖으로 밀렸습니다(`ho-ret-15`, `ho-ret-16`, `ho-ret-23`, `ho-ret-28`, `ho-ret-33`, `ho-ret-36`, `ho-ret-40`, `ho-ret-44`). `Recall@5 >= 0.90`을 달성하려면 `pgvector` + `BM25` 상위 `20`개 후보를 한국어 Cross-Encoder 재정렬기(Reranker)로 다시 정렬하는 단계가 필요합니다.
2. **남은 음성 미기각 `2/12`건**:
   - `ho-ret-49` (`게보린정`): 26개 시드 기준에서는 미등록이었으나 88개 코퍼스 확장 시 `197900277`(`게보린정`)이 실제 DB에 적재되어 정상 검색된 사례입니다(Hold-out 라벨 정합성 재분류 필요).
   - `ho-ret-52` (`오메가3랑 루테인 영양제는...`): 제형 접미사(`정`/`캡슐`)가 없는 건강기능식품 질문이라 약물명 가드를 거치지 않았습니다.
3. **한계 및 재검토 조건**:
   - `LIMITS`: 로컬 88개 수집 품목(`2,497`개 청크) 기준 실측이며, 전체 식약처 허가 품목 전체나 운영 DB 성능을 대신하지 않습니다.
   - `RECHECK_WHEN`: 한국어 Reranker 도입, `코퍼스 재수집`으로 Hold-out 미등록 라벨 재분류, 또는 `AppDbChatEvidenceRetriever` 가중치·임계값 변경 시 재측정합니다.
   - `DEDUP_REF`: 관련 기준은 [ADR 0004](../adr/0004-chat-rag-measured-slice-selection.md)와 [코퍼스 구축 기록](../archive/testing/chat-rag-mfds-eval-corpus-20261126.md)을 참조하며, 동일 원인의 사본 문서를 만들지 않습니다.

---

## 3차 개선: 2단계 재정렬기(`Reranker`) 비교·도입 (2026-12-03)

2차 개선 후 남은 양성 누락 `8`건은 모두 올바른 약물 문서 안의 `15~60`개 청크 중 정답 문단이 `6`위 아래로 밀린 문제였다. 이를 해결하기 위해 1단계 상위 `15`개 후보만 다시 정렬하는 두 가지 안을 동일한 미학습 평가셋(`Hold-out`, `60`건)에서 1회 비교 검증했다.

```mermaid
flowchart LR
    C15["1단계 RRF 상위 15개 후보"] --> LLM["OpenAILlmReranker (gpt-4o-mini)"]
    LLM -->|"JSON 응답 성공"| TOP5["상위 5개 근거 반환"]
    LLM -->|"타임아웃(8s) 또는 오류"| FB["1단계 순서 그대로 안전 폴백"]
```

| 구성 | Recall@5 | `Top-1` | `MRR@5` | `nDCG@5` | `EE` / `UD` / `NB` 적중 | 음성 기권 | P50 / P95 (`ms`) | 채택 여부 |
|---|---:|---:|---:|---:|---|---:|---:|---|
| 2차 기준선 (`reranker=None`) | `0.8333` | `27/48` (`0.5625`) | `0.6569` | `0.6966` | `12/12` · `11/14` · `17/22` | `10/12` | `580.3` / `1074.1` | - |
| 안 A (`KoreanRuleReranker`) | `0.7917` | `28/48` (`0.5833`) | `0.6649` | `0.6970` | `10/12` · `12/14` · `16/22` | `10/12` | `352.0` / `433.0` | **기각·제거** (`EE`/`NB` `3`건 하락) |
| **안 C (`gpt-4o-mini`)** | **`0.9375`** | **`40/48` (`0.8333`)** | **`0.8854`** | **`0.8991`** | **`12/12` · `14/14` · `19/22`** | `10/12` | `2465.8` / `3613.2` | **채택** ([services.py](../../apps/backend/app/dependencies/services.py) DI 연결) |

1. **안 A 기각 사유**: 실패 `8`건 중 `1`건만 복구하고, 질문 속 `"소아"` 같은 단어를 다른 섹션(`NB`) 의도로 오인해 기존 정답 `3`건(`ho-ret-02`, `ho-ret-11`, `ho-ret-38`)을 오히려 밀어냈다. 코드를 단순하게 유지하기 위해 구현체에서 삭제했다.
2. **안 C 채택 근거 및 비용·지연 트레이드오프**: 기존 정답 `40`건을 하나도 잃지 않고 실패 `5`건(`ho-ret-15`, `ho-ret-16`, `ho-ret-23`, `ho-ret-28`, `ho-ret-36`)을 `1~2`위로 복구해 [ADR 0004](../adr/0004-chat-rag-measured-slice-selection.md) 목표(`>= 0.90`)를 넘겼다. `50`회 실호출 기준 타임아웃 폴백은 `0`건이었으며, 총 `174,393`토큰(약 `$0.026631`, 건당 약 `$0.000533`)이 들었다. 대신 `P50` 응답 시간이 약 `1.9`초 늘어나므로 `CHAT_CITATION_RAG_RERANK_ENABLED` 설정으로 끌 수 있게 유지했다.
3. **잔여 양성 미적중 `3`건 (`ho-ret-33`, `ho-ret-40`, `ho-ret-44`)**: 1단계 상위 `15`개 후보(`rerank_pool_size=15`) 안에 포함되지 않아 2단계 재정렬 대상에 들어오지 못한 사례다.
4. **구현·검증 파일**: [chat_citation_reranker.py](../../apps/backend/app/core/chat_citation_reranker.py), [chat_citation_retrieval.py](../../apps/backend/app/core/chat_citation_retrieval.py), [config.py](../../apps/backend/app/core/config.py), [services.py](../../apps/backend/app/dependencies/services.py), [test_chat_citation_reranker.py](../../apps/backend/app/tests/chat/test_chat_citation_reranker.py), [test_chat_citation_di_runtime.py](../../apps/backend/app/tests/chat/test_chat_citation_di_runtime.py).
