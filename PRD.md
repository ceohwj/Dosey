# Dosey 개인 프로젝트 방향

상태: 개인 프로젝트 목적 확정, **복약 Chat RAG 실측 고도화 v1 실측 완료(2026-12-03, PR #17~#21)**. 이 문서는 미래 제품 범위를 결정하며 현재 기능 완료·배포 승인 기록을 대신하지 않는다.

## 목적

기존 팀 프로젝트를 바탕으로 특정 기능을 고도화하고, 설계 판단·구현·테스트·측정 근거를 설명할 수 있는 개인 포트폴리오로 발전시킨다. 향후 1~2개월의 우선 방향은 기능 고도화와 포트폴리오이며, 실제 사용자 대상 공개는 이 목적만으로 승인되지 않는다.

## 범위 결정

Human Owner가 다음 고도화 기능을 선정한다. 각 기능은 사용자 문제, 포함/제외 범위, 현재 baseline, 목표, 평가 데이터와 재현 명령, 통합 범위, 안전 조건을 먼저 기록한다. OCR·검색·생성·사용자 화면을 모두 동시에 개편하는 것을 기본 범위로 삼지 않는다.

정확도·검색 품질·생성 품질·지연시간 같은 지표는 해당 기능에 적합한 경우만 선택한다. 실제 비교 결과 없이 성능 향상을 주장하지 않는다. 합성/승인 데이터와 baseline·candidate 버전을 고정하고, 결과와 제한 사항을 함께 설명한다.

## 선정된 고도화 기능 (실측 완료)

- **복약 Chat RAG 실측 고도화 v1** (2026-11-25 선정 → **2026-12-03 PR #17~#21 실측 완료**): 복약 Chat Q&A 한 흐름에서 `pgvector + BM25` 하이브리드 검색, `[제품명 | 섹션명]` 문맥 청킹·약물명 가드, `gpt-4o-mini` 2단계 재정렬기, `rule_plus_nli` Citation 판정기를 같은 평가셋으로 측정해 **Hold-out `Recall@5 = 0.9375`, `Top-1 = 0.8333`, `E2E 10/10`, Critical 오인용 `0건`**을 달성했다.
- 결정: [ADR 0004](docs/adr/0004-chat-rag-measured-slice-selection.md). 정본: [제품 요구사항](docs/designs/guide-chat/chat-rag-measured-slice-requirements.md), [기능 명세](docs/designs/guide-chat/chat-rag-measured-slice-design.md), [구현 계획](docs/designs/guide-chat/chat-rag-measured-slice-plan.md), [중간 실측·비교 결과](docs/designs/guide-chat/chat-rag-measured-slice-results.md), [검색 실패 분석 및 3차 개선 기록](docs/failures/20261202-chat-rag-retrieval-failure-analysis.md).
- 이 완료 기록은 공유 계약 변경, Source 이용 승인, 외부 공개를 승인하지 않는다.

## 다음 착수 대상 (Chat RAG v1 실측 완료 후)

**복약 Chat RAG 실측 고도화 v1**의 1차 목표(`Recall@5 >= 0.90`, `Critical` 오인용 0건)를 달성했으므로, 아래 두 작업을 순서대로 검토·착수한다. 이 백로그 등록은 공유 계약 변경이나 외부 공개를 미리 승인하지 않는다.

1. **처방전 미등록 로그인 사용자 복약 챗봇 허용**: 회원가입·로그인한 사용자가 처방전을 먼저 등록하지 않아도 일반 의약품·복약 질문을 할 수 있도록 세션 생성, API 계약, 화면 흐름을 확장한다.
2. **무료 로컬 한국어 OCR 모델 전환 및 3종 비교 실험**: 기존 유료·만료 외부 OCR API(CLOVA)를 대체하기 위해 Apple M2 16GB 로컬 환경에 부담이 적은 Hugging Face 무료 경량 모델 3종(`PP-OCRv5 Korean ONNX / RapidOCR`, `Surya OCR`, `Qwen2.5-VL-3B-Instruct 4bit (MLX)`)을 기존 처방전 평가셋([OCR 평가 디렉터리](tests/fixtures/ocr/evaluation))으로 비교 측정한 뒤 최종 모델을 결정한다.

## 완료 기준

- 기능의 문제·대안·선택 이유와 남은 tradeoff를 설명할 수 있다.
- 현재 runtime 연결과 target/proposed 구현을 구분한다.
- 변경된 경계의 관련 테스트/eval과 필요한 Frontend→API→Backend/Worker 연결 근거가 있다.
- 시연은 해당 데이터·안전·동의·공개 조건 안에서 재현 가능하다.
- Human Owner가 결과와 제한 사항을 검토한다. Agent 검토는 근거이며 승인 대행이 아니다.

## 정본 안내

- [프로젝트 소개](README.md): 설치·환경 설정과 전체 구조.
- [문서 인덱스](docs/README.md): 현행 정본 문서와 과거 팀 이력(`docs/archive/`) 구분.
- [아키텍처](docs/architecture.md), [API](docs/api.md), [schema](docs/data-schema.md), [계약 상태](docs/contracts/README.md): 기술 구조와 공유 의미.
- [디자인](DESIGN.md): 현재 Report/clinic 범위. 다른 화면의 설계는 해당 문서·DTO를 사용한다.
- [테스트](docs/testing.md), [안전](docs/privacy-safety.md), [보안](SECURITY.md): 검증과 보호 조건.
- [Agent 운영](docs/ai/workflow.md), [작업 템플릿](docs/ai/task-template.md), [기능 설계 템플릿](docs/designs/README.md): 실행과 반복 설계 규격.

새 ARCHITECTURE.md·RULES.md·TASK.md·MEMORY.md를 추가해 기존 정본을 복제하지 않는다. 기능 선정 이후 작업별 명세와 기존 Decision/ADR를 연결한다.
