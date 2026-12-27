# 비처방전 로그인 사용자 복약 챗봇 구현 계획

- **설계 문서**: `./chat-without-prescription-design.md`
- **진행 방식**: **2번 방식** (설계·`CONTRACT_REQUEST` 승인 후 구현 → 완료 시 `dosey_reviewer` 최종 독립 검토)
- **예상 변경 파일**:
  - `apps/backend/app/models/chat.py`
  - `apps/backend/alembic/versions/` (신규 forward migration 1개, `down_revision = "927a1b2c3d4e"`)
  - `apps/backend/app/dtos/chat.py`
  - `apps/backend/app/apis/v1/chat_routers.py`
  - `apps/backend/app/repositories/chat_repository.py`
  - `apps/backend/app/services/chat.py`
  - `apps/backend/app/services/job_status.py`
  - `apps/backend/app/services/chat_ai/__init__.py`
  - `apps/backend/app/services/chat_ai/schemas.py`
  - `apps/backend/app/services/chat_ai/prompt.py`
  - `apps/frontend/src/api/chat.ts`
  - `apps/frontend/src/pages/ChatPage.tsx`
  - `apps/frontend/src/pages/ChatPage.css`
  - `apps/frontend/src/dev-preview/previewFixtures.ts`
  - `docs/contracts/current/medication-chat-ai-backend.md`
  - `docs/api.md`
  - `docs/data-schema.md`
  - `tests/contract/`, `apps/backend/app/tests/`, `apps/frontend/tests/`

## 단계별 작업

### Step 0. 승인 게이트 확인 (완료)
- [x] Human Owner의 설계서 및 `CONTRACT_REQUEST` 승인 확인 (2026-12-27)
- [x] `prompt_version` 처리 방식 확정 (비처방전 전용 프롬프트 분리: `chat-prompt-v6-general`, `chat-prompt-v7-closed-demo-evidence-general`, `chat-prompt-v7-claim-citation-general`)
- [x] `docs/ai/workflow.md`·`docs/designs/_template/design.md` 분리 PR 여부 확인 (현재 브랜치에 함께 유지)

### Step 1. DB 스키마 및 마이그레이션
- [x] `ChatSession.prescription_id`, `prescription_version_id`를 `nullable=True`로 변경하고 `prescription` 관계를 `Mapped["Prescription | None"]`으로 수정
- [x] `chk_chat_session_prescription_pair` CHECK 제약을 포함한 단일 forward migration 작성 (`928a1b2c3d4e`, `down_revision = "927a1b2c3d4e"`)
- [x] `python3 scripts/ci/check_database_logic.py` 통과 확인 (Trigger/RLS/Procedure/UDF 0건)

### Step 2. Backend API·서비스·AI Core 안전 경계 구현
- [x] `ChatSessionData` required+nullable 정렬 및 `POST /api/v1/chat-sessions`, `GET /api/v1/chat-sessions/latest` 추가
- [x] `ChatRepository` 일반 세션 생성(`get_or_create_self_profile_id`)·최신 조회 추가
- [x] `ChatService` 일반 세션(`prescription_id is None`) 버전 검증 분기 및 `medications=[]` 전달 (`ConsentPurpose.CHAT`, 직렬화, 실패 쌍 저장 유지)
- [x] `JobStatusService._chat_result_url()` `prescription is None` 방어 분기 추가
- [x] `ChatReplyInput.prescription_id` nullable, `ChatGenerationInput.medications` `default_factory=list`, `medications=[]` 전용 프롬프트 3종 분기 반영

### Step 3. Frontend 일반 상담 모드 구현
- [x] `apps/frontend/src/api/chat.ts` 타입 nullable 정렬 및 신규 API 함수 2종 추가
- [x] `ChatPage.tsx`·`ChatPage.css`: `404 PRESCRIPTION_NOT_FOUND` 시 일반 모드 진입, 잘못된 `prescription_id` 쿼리 무음 폴백 방지
- [x] 일반 상담 배지, 일반 상담용 프리셋, 비차단 처방전 등록 링크 추가 (중복 버튼 제거)

### Step 4. 테스트·정본 문서·정적 검증
- [x] 비DB 계약·단위·Frontend 테스트 작성 및 통과 (`test_prescription_version_dto_contract.py` 포함 재검증)
- [ ] 로컬 PostgreSQL 기동 후 DB 연동 API·저장소·동시성·마이그레이션(`upgrade`/`downgrade`) 테스트 실행
- [x] `docs/contracts/current/medication-chat-ai-backend.md`, `docs/contracts/README.md`, `docs/api.md`, `docs/data-schema.md` 갱신
- [x] `ruff check`, `ruff format --check`, `mypy`, `tsc`, `vite build`, `check_agent_hygiene.py`, `git diff --check`

### Step 5. 최종 독립 검토 (2번 방식 + 외부 교차 검토 안 A)
- [x] 구현 작업자 변경 고정 후 `dosey_reviewer`(`Gemini Carbon (High)`) 1차 독립 검토 실행
- [x] `BLOCKING`/`HIGH`/`MEDIUM` 지적 해소 및 관련 비DB 테스트 재실행
- [x] Claude Code 외부 교차 검토(`e197562d4b284a688856921d4f99da75`, `packet_sha256: b647ce52...`, `BLOCKING` 0건) 완료 및 `MEDIUM` 2건·`LOW` 3건 반영
- [ ] `develop` 대상 PR 생성 및 GitHub Actions CI(PostgreSQL·마이그레이션 포함) 확인 (자동 머지·배포 없음)

## 완료 체크리스트
- [ ] 현재 runtime 연결과 미연결/목표 상태를 문서에 구분해 기록함
- [ ] 실제 secret·환자정보가 포함되지 않음을 확인함
- [ ] `PUBLIC_TRACK_F_ENABLED=false` 등 외부 공개 게이트 닫힘 상태를 유지함
