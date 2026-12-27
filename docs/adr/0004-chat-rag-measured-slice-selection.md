# ADR 0004: 복약 Chat RAG 실측 고도화 v1 선정과 측정 기준

- 상태: Accepted (기능 선정과 측정 기준만. 구현·공유 계약 변경·Source 이용·공개는 승인하지 않음)
- 결정일: 2026-11-25 (KST)
- 결정자: Human Owner
- 근거 문서: [제품 요구사항](../designs/guide-chat/chat-rag-measured-slice-requirements.md) 10절, [기능 명세](../designs/guide-chat/chat-rag-measured-slice-design.md), [구현 계획](../designs/guide-chat/chat-rag-measured-slice-plan.md)

## 배경

[PRD](../../PRD.md)는 Human Owner가 다음 고도화 기능을 선정하고, 기능마다 baseline·목표·평가 데이터·안전 조건을 먼저 기록하도록 정했다. 복약 Chat은 답변에 근거와 인용을 연결하지 않는다. 검색 구성과 Citation 판정기도 같은 평가셋으로 비교한 기록이 없다. 2026-11-25 확인 결과 로컬 pgvector 인덱스는 비어 있었다.

## 결정

1. **기능 선정**: "복약 Chat RAG 실측 고도화 v1"(Chat Q&A 한 흐름, 4주)을 다음 고도화 기능으로 선정한다.
2. **측정 기준**: 결과를 본 뒤 기준을 바꾸지 않는다.
   - 최종 검색 구성 Recall@5 ≥ 0.90 (평가용 분할)
   - 단계 제거: Recall@5 차이의 paired bootstrap 95% CI 하한 ≥ −0.03이고 P95 지연이 줄 때
   - Claim Support Precision ≥ 0.95, Citation Coverage ≥ 0.95
   - Critical Unsupported Claim 0건. Critical Claim이 30건 이상일 때만 판정
   - 판정기 채택: Macro F1 ≥ 0.80, κ ≥ 0.70, FSR ≤ 0.05, Critical 오인용 0건. 모두 탈락하면 검증기를 연결하지 않고 인용 표시를 막음
   - `neutral` Claim은 비치명적 일반 안내만 "확인 필요"로 표시하고 지표 분모에 포함. Critical·`contradict` Claim은 항상 제외
   - Safety 회귀셋 `SAFETY_REGRESSION` 93건은 최종 1회만 사용, 악화 0건
3. **Source**: nedrug 허가사항 XML(효능효과·용법용량·사용상의 주의사항), 약 200개 제품, 흔한 성분 군집 중심. 원문은 로컬 private 디렉터리에만 둔다. 이용 조건이 불명확하면 코퍼스 작업을 멈추고 다시 결정한다.
   - **2026-11-26 보완 결정 (Human Owner)**: 비공개 로컬 평가 코퍼스 구축 범위를 공공데이터포털 API `15095677` (`getDrugPrdtPrmsnDtlInq06`) 30~50개 시드 품목으로 좁혀 진행했다(실측 수집 26개 품목·964청크, 상세 기록: [코퍼스 구축 기록](../archive/testing/chat-rag-mfds-eval-corpus-20261126.md)). 기존 채택 기준(Recall@5 ≥ 0.90, FSR ≤ 0.05 등) 자체는 바꾸지 않는다.
   - **2026-12-15 1회 블라인드 검증 기록 (PR #21 `82e1fce` 무수정 기준)**: 로컬 비공개 평가셋 `blind-eval-v1`(검색 `100`건 = 양성 `75` · 음성 `25`, E2E `15`건, `SHA-256: c8598eb0842e8f843b5a0b44087caa1fa384517b5d186baff2525eeb6e6550e3`)을 1회 실측한 결과 양성 검색 `Recall@5 0.9467` (`71/75`), `Top-1 0.8667`, E2E 양성 `SUPPORTED` 정밀도 `1.0000` (`16/16`), `Critical` 미지지 인용 `0`건으로 본 ADR 검색 목표(`>= 0.90`)를 미공개 데이터에서도 충족했다. 세부 결과와 후속 과제(액제 접미사·응급 사전 가드·영양제 기권)는 [검색 실패 분석 기록](../failures/20261202-chat-rag-retrieval-failure-analysis.md)에 남긴다.
4. **Chat DTO**: 하위 호환 선택 필드 추가만 허용한다. 실제 계약 변경은 baseline 추적 뒤 `CONTRACT_REQUEST`로 따로 결정한다.
5. **외부 API**: OpenAI만 사용하고 LLM Judge는 생성 모델과 다른 모델을 쓴다. 보내는 내용은 합성 질의와 공개 문서로 한정한다. 4주 합계 US$30, 80%에서 멈춘다.

## 검토한 대안

| 대안 | 제외 이유 |
| --- | --- |
| 단계 제거 허용폭 −0.02 유지 | 질의 150~200건에서는 CI 폭이 넓어 어떤 단계도 제거할 수 없을 가능성이 큼 |
| e약은요 OpenAPI 함께 사용 | natural-key blocker와 새 청크 경로가 필요해 4주 범위를 넘음. 후속 확장 후보 |
| 판정기 모두 탈락 시 최고점 채택 | 기준 미달 검증기를 의료 답변에 연결하는 것은 fail-closed 원칙과 맞지 않음 |
| Judge를 다른 Provider로 | 새 의존성·키·비용 경로가 추가됨 |

## 영향

- 보안·개인정보: 실제 환자정보·처방전을 쓰지 않는다. 외부 API에는 합성 질의와 공개 문서만 보낸다.
- 운영: Production 공개나 실제 사용자 활성화를 포함하지 않는다.
- 테스트: 평가 실행마다 dataset·corpus·config hash, model·prompt version, commit, 명령을 기록한다.
- 이 ADR은 `LICENSE_VERIFIED` 등 Source 이용 승인, 공유 계약 변경, 외부 승인 gate를 대신하지 않는다.

## 실측 완료 기록 (2026-12-03, PR #17~#21)

- **코퍼스 확장**: 로컬 비공개 평가 코퍼스를 `114`개 활성 문서 · `2,497`개 청크(`127.0.0.1:5433`)로 확장하고 `[제품명 | 섹션명]` 문맥 접두어로 재임베딩했다.
- **최종 파이프라인 및 Hold-out 실측(`60`건 검색 · `60`쌍 인용 판정 · `10`건 E2E)**:
  - 검색(`AppDbChatEvidenceRetriever` + 약물명 가드 + `OpenAILlmReranker` `gpt-4o-mini`): `Recall@5 = 0.9375` (기준 `>= 0.90` 달성), `Top-1 = 0.8333`, `MRR@5 = 0.8854`, `nDCG@5 = 0.8991`, 음성 기각 `10/12`.
  - 생성·인용 검증(`gpt-4o` `strict json_schema` + `rule_plus_nli`): `E2E 10/10` 성공, `Critical 오인용 0건`.
- **유지된 경계**: 이 실측 완료는 로컬 실험·포트폴리오 근거 범위이며, `PUBLIC_TRACK_F_ENABLED=false` 및 [외부 승인 게이트](../release-gates/post-mvp-1-external-approvals.md) 해제를 의미하지 않는다.

## 관련 Issue와 PR

- **관련 PR**: PR #17(`ddee57a`, Chat RAG 실측 고도화 v1) · PR #18(`f072cae`, 로컬 근거 검증 연결) · PR #19(`68d40a8`, `pgvector` 하이브리드 검색 및 JSON 스키마) · PR #20(`59d3e95`, 문맥 청킹 및 약물명 가드) · PR #21(`82e1fce`, `gpt-4o-mini` 2단계 재정렬기).
- **결과 문서**: [중간 실측·비교 결과](../designs/guide-chat/chat-rag-measured-slice-results.md) · [검색 실패 분석 및 3차 개선 기록](../failures/20261202-chat-rag-retrieval-failure-analysis.md).
