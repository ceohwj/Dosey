import re
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from pydantic import ValidationError

from app.core.errors import ApiError, ErrorDetail
from app.dtos.chat import (
    ChatCitationItem,
    ChatCitationVerdict,
    ChatMessageData,
    ChatRole,
    ChatSessionData,
    SendChatMessageData,
    SendChatMessageRequest,
)
from app.models.chat import (
    ChatCitation,
    ChatCitationClaimKind,
    ChatGenerationStatus,
    ChatMessage,
    ChatSession,
    ChatSessionStatus,
)
from app.models.chat import ChatCitationVerdict as ModelChatCitationVerdict
from app.models.chat import ChatRole as ModelChatRole
from app.models.user_consents import ConsentPurpose
from app.models.users import User
from app.repositories.chat_repository import ChatRepository
from app.repositories.prescription_repository import PrescriptionRepository
from app.services.chat_ai import (
    ChatEngine,
    ChatGenerationFailedError,
    ChatHistoryPair,
    ChatMedicationInput,
    ChatReplyInput,
    ChatServiceUnavailableError,
    ChatTimeoutError,
    ChatVerifiedCitation,
)
from app.services.chat_ai.schemas import ChatHistoryItem

_TIMEOUT_ERROR_MESSAGE = "OpenAI 호출이 제한 시간 내에 완료되지 않았습니다."
_UNAVAILABLE_ERROR_MESSAGE = "OpenAI 서비스 호출에 실패했습니다."
_GENERATION_FAILED_ERROR_MESSAGE = "챗봇 응답 생성 처리 중 오류가 발생했습니다."
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
HISTORY_PAIR_LIMIT = 3
HISTORY_CANDIDATE_SCAN_LIMIT = 30
HISTORY_TOTAL_CHARACTER_LIMIT = 12_000


def _to_citation_item(citation: ChatCitation | ChatVerifiedCitation) -> ChatCitationItem:
    return ChatCitationItem(
        claim_key=citation.claim_key,
        claim_text=citation.claim_text,
        verdict=ChatCitationVerdict(citation.verdict),
        source_code=citation.source_code,
        source_version=citation.source_version,
        locator=citation.locator,
        display_order=citation.display_order,
    )


def _require_nonblank_str(value: object, *, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ChatGenerationFailedError(f"{field_name} must be a string")
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise ChatGenerationFailedError(f"{field_name} must be non-blank and at most {max_length} characters")
    return trimmed


def _validate_citation_verdict_and_evidence(
    citation: ChatVerifiedCitation,
) -> tuple[ChatCitationClaimKind, ModelChatCitationVerdict, str | None]:
    try:
        claim_kind = ChatCitationClaimKind(citation.claim_kind)
    except ValueError as exc:
        raise ChatGenerationFailedError("invalid citation claim_kind") from exc

    try:
        verdict = ModelChatCitationVerdict(citation.verdict)
    except ValueError as exc:
        raise ChatGenerationFailedError("invalid citation verdict") from exc

    if claim_kind == ChatCitationClaimKind.CRITICAL and verdict == ModelChatCitationVerdict.NEEDS_VERIFICATION:
        raise ChatGenerationFailedError("critical claim cannot have NEEDS_VERIFICATION verdict")

    content_sha256: str | None = None
    if citation.content_sha256 is not None:
        if not isinstance(citation.content_sha256, str) or not _SHA256_HEX_RE.fullmatch(citation.content_sha256):
            raise ChatGenerationFailedError("content_sha256 must be a 64-character lowercase hex digest")
        content_sha256 = citation.content_sha256

    if citation.knowledge_chunk_id is not None and not isinstance(citation.knowledge_chunk_id, UUID):
        raise ChatGenerationFailedError("knowledge_chunk_id must be a UUID or None")

    if verdict == ModelChatCitationVerdict.SUPPORTED and (
        citation.knowledge_chunk_id is None or content_sha256 is None
    ):
        raise ChatGenerationFailedError("SUPPORTED citation requires knowledge_chunk_id and content_sha256")

    return claim_kind, verdict, content_sha256


def _validate_single_citation(
    citation: ChatVerifiedCitation,
    *,
    seen_claim_keys: set[str],
    seen_display_orders: set[int],
) -> ChatVerifiedCitation:
    if isinstance(citation.display_order, bool) or not isinstance(citation.display_order, int):
        raise ChatGenerationFailedError("display_order must be an integer")
    if citation.display_order < 1 or citation.display_order in seen_display_orders:
        raise ChatGenerationFailedError("display_order must be >= 1 and unique")
    seen_display_orders.add(citation.display_order)

    claim_key = _require_nonblank_str(citation.claim_key, field_name="claim_key", max_length=64)
    if claim_key in seen_claim_keys:
        raise ChatGenerationFailedError("claim_key must be unique per message")
    seen_claim_keys.add(claim_key)

    claim_text = _require_nonblank_str(citation.claim_text, field_name="claim_text", max_length=1000)
    source_code = _require_nonblank_str(citation.source_code, field_name="source_code", max_length=100)
    source_version = _require_nonblank_str(citation.source_version, field_name="source_version", max_length=200)
    locator = _require_nonblank_str(citation.locator, field_name="locator", max_length=500)
    cited_text = (
        None
        if citation.cited_text is None
        else _require_nonblank_str(citation.cited_text, field_name="cited_text", max_length=2000)
    )
    claim_kind, verdict, content_sha256 = _validate_citation_verdict_and_evidence(citation)

    return ChatVerifiedCitation(
        claim_key=claim_key,
        claim_text=claim_text,
        claim_kind=claim_kind.value,
        verdict=verdict.value,
        source_code=source_code,
        source_version=source_version,
        locator=locator,
        display_order=citation.display_order,
        knowledge_chunk_id=citation.knowledge_chunk_id,
        content_sha256=content_sha256,
        cited_text=cited_text,
    )


def _validate_verified_citations(citations: list[ChatVerifiedCitation] | None) -> list[ChatVerifiedCitation] | None:
    if citations is None:
        return None
    if not isinstance(citations, list):
        raise ChatGenerationFailedError("citations must be a list or None")
    if not citations:
        return []
    seen_claim_keys: set[str] = set()
    seen_display_orders: set[int] = set()
    validated = [
        _validate_single_citation(
            citation,
            seen_claim_keys=seen_claim_keys,
            seen_display_orders=seen_display_orders,
        )
        for citation in citations
    ]
    return sorted(validated, key=lambda item: item.display_order)


def _to_message_data(message: ChatMessage) -> ChatMessageData:
    raw_citations = getattr(message, "citations", None)
    citations: list[ChatCitationItem] | None = None
    if raw_citations:
        ordered_citations = sorted(raw_citations, key=lambda item: item.display_order)
        citations = [_to_citation_item(citation) for citation in ordered_citations]
    return ChatMessageData(
        message_id=message.id,
        role=ChatRole(message.role),
        content=message.content,
        generation_status=str(message.generation_status),
        created_at=message.created_at,
        citations=citations,
    )


class ChatConsentGate(Protocol):
    async def require_for_intake(self, *, user: User, purpose: ConsentPurpose) -> None: ...


def _ensure_reply_input_allowed(chat_session: ChatSession, chat_input: ChatReplyInput) -> None:
    if chat_session.prescription_version_id is not None and not chat_input.medications:
        raise ChatGenerationFailedError("처방전 세션의 약물 목록이 비어 있습니다.")


def _ensure_current_version(chat_session: ChatSession) -> None:
    if chat_session.prescription_id is None and chat_session.prescription_version_id is None:
        return
    if (
        chat_session.prescription is None
        or chat_session.prescription_version_id != chat_session.prescription.active_version_id
    ):
        raise ApiError(
            status_code=409,
            code="PRESCRIPTION_VERSION_CONFLICT",
            message="처방 정보가 변경되어 이전 대화를 현재 결과로 사용할 수 없습니다.",
            details=[ErrorDetail(field="session_id", reason="ACTIVE_VERSION_MISMATCH")],
        )


class ChatService:
    def __init__(
        self,
        prescription_repository: PrescriptionRepository,
        chat_repository: ChatRepository,
        engine: ChatEngine,
        consent_gate: ChatConsentGate,
        *,
        history_context_enabled: bool = False,
    ) -> None:
        self._engine = engine
        self._prescription_repo = prescription_repository
        self._chat_repo = chat_repository
        self._consent_gate = consent_gate
        self._history_context_enabled = history_context_enabled

    async def _reject_stale_generation(
        self,
        *,
        chat_session: ChatSession,
        assistant_message: ChatMessage,
        completed_at: datetime,
    ) -> None:
        if chat_session.prescription_id is None:
            return
        if await self._chat_repo.lock_if_current_version(chat_session=chat_session):
            return
        await self._chat_repo.commit_failed_message_pair(
            assistant_message,
            error_code="PRESCRIPTION_VERSION_STALE",
            error_message="처방 정보가 변경되어 생성 결과를 현재 결과로 사용할 수 없습니다.",
            completed_at=completed_at,
        )
        raise ApiError(
            status_code=409,
            code="PRESCRIPTION_VERSION_CONFLICT",
            message="처방 정보가 변경되었습니다. 최신 처방으로 다시 질문해 주세요.",
            details=[ErrorDetail(field="session_id", reason="ACTIVE_VERSION_MISMATCH")],
        )

    @staticmethod
    def _select_history(
        pairs: list[tuple[ChatMessage, ChatMessage]],
    ) -> list[ChatHistoryPair]:
        selected: list[ChatHistoryPair] = []
        total_characters = 0
        for user_message, assistant_message in pairs:
            try:
                item = ChatHistoryItem.model_validate(
                    {"question": user_message.content, "answer": assistant_message.content}
                )
            except ValidationError:
                continue
            pair_characters = len(item.question) + len(item.answer)
            if total_characters + pair_characters > HISTORY_TOTAL_CHARACTER_LIMIT:
                break
            selected.append(ChatHistoryPair(question=item.question, answer=item.answer))
            total_characters += pair_characters
            if len(selected) == HISTORY_PAIR_LIMIT:
                break
        selected.reverse()
        return selected

    async def create_general_session(self, *, user: User) -> ChatSessionData:
        # 비처방전 일반 복약 상담 계약: 로그인 사용자의 SELF 프로필 기준으로 처방전 없는 활성 세션을 만듭니다.
        chat_session = await self._chat_repo.create_general_session(user=user)
        return ChatSessionData(
            session_id=chat_session.id,
            prescription_id=None,
            prescription_version_id=None,
            session_status=str(chat_session.session_status),
            created_at=chat_session.created_at,
        )

    async def get_latest_general_session(self, *, user: User) -> ChatSessionData:
        # 재접속 복구: 기존 활성 일반 세션이 있으면 반환하고, 없으면 새로 만들지 않습니다.
        chat_session = await self._chat_repo.get_latest_general_session_owned(user_id=user.id)
        if chat_session is None:
            raise ApiError(
                status_code=404,
                code="CHAT_SESSION_NOT_FOUND",
                message="대화 세션을 찾을 수 없습니다.",
                details=[ErrorDetail(field="session_id", reason="NOT_FOUND")],
            )
        return ChatSessionData(
            session_id=chat_session.id,
            prescription_id=None,
            prescription_version_id=None,
            session_status=str(chat_session.session_status),
            created_at=chat_session.created_at,
        )

    async def create_session(self, *, user: User, prescription_id: UUID) -> ChatSessionData:
        # 채팅 세션 생성 Backend 계약: 확정 처방을 기준으로 챗봇 세션을 만듭니다.
        prescription = await self._prescription_repo.get_owned_for_version_update(
            prescription_id=prescription_id,
            user_id=user.id,
        )
        if prescription is None:
            raise ApiError(
                status_code=404,
                code="PRESCRIPTION_NOT_FOUND",
                message="처방 정보를 찾을 수 없습니다.",
                details=[ErrorDetail(field="prescription_id", reason="NOT_FOUND", rejected_value=str(prescription_id))],
            )

        chat_session = await self._chat_repo.create_session(prescription=prescription)
        return ChatSessionData(
            session_id=chat_session.id,
            prescription_id=prescription.id,
            prescription_version_id=chat_session.prescription_version_id,
            session_status=str(chat_session.session_status),
            created_at=chat_session.created_at,
        )

    async def get_latest_session_for_prescription(self, *, user: User, prescription_id: UUID) -> ChatSessionData:
        # 재접속 복구 Backend 계약(#295): 기존 세션이 있으면 반환하고, 없으면 새로 만들지 않습니다.
        prescription = await self._prescription_repo.get_owned(prescription_id=prescription_id, user_id=user.id)
        if prescription is None:
            raise ApiError(
                status_code=404,
                code="PRESCRIPTION_NOT_FOUND",
                message="처방 정보를 찾을 수 없습니다.",
                details=[ErrorDetail(field="prescription_id", reason="NOT_FOUND", rejected_value=str(prescription_id))],
            )

        chat_session = await self._chat_repo.get_latest_session_for_prescription_owned(
            prescription_id=prescription_id,
            user_id=user.id,
        )
        if chat_session is None:
            raise ApiError(
                status_code=404,
                code="CHAT_SESSION_NOT_FOUND",
                message="대화 세션을 찾을 수 없습니다.",
                details=[ErrorDetail(field="prescription_id", reason="NOT_FOUND", rejected_value=str(prescription_id))],
            )

        _ensure_current_version(chat_session)

        return ChatSessionData(
            session_id=chat_session.id,
            prescription_id=prescription.id,
            prescription_version_id=chat_session.prescription_version_id,
            session_status=str(chat_session.session_status),
            created_at=chat_session.created_at,
        )

    async def list_messages(self, *, user: User, session_id: UUID) -> list[ChatMessageData]:
        chat_session = await self._chat_repo.get_session_owned(session_id=session_id, user_id=user.id)
        if chat_session is None:
            raise ApiError(
                status_code=404,
                code="CHAT_SESSION_NOT_FOUND",
                message="대화 세션을 찾을 수 없습니다.",
                details=[ErrorDetail(field="session_id", reason="NOT_FOUND", rejected_value=str(session_id))],
            )
        _ensure_current_version(chat_session)
        messages = await self._chat_repo.list_messages(session=chat_session)
        return [_to_message_data(message) for message in messages]

    async def send_message(
        self,
        *,
        user: User,
        session_id: UUID,
        request: SendChatMessageRequest,
    ) -> SendChatMessageData:
        # 실시간 복약 챗봇 응답 Backend 계약: 사용자 질문 저장 → OpenAI 단일 응답 생성 → 저장.
        chat_session = await self._chat_repo.get_session_owned_for_update(session_id=session_id, user_id=user.id)
        if chat_session is None:
            raise ApiError(
                status_code=404,
                code="CHAT_SESSION_NOT_FOUND",
                message="대화 세션을 찾을 수 없습니다.",
                details=[ErrorDetail(field="session_id", reason="NOT_FOUND", rejected_value=str(session_id))],
            )

        if chat_session.session_status != ChatSessionStatus.ACTIVE:
            raise ApiError(
                status_code=409,
                code="CONFLICT",
                message="종료된 대화 세션에는 메시지를 추가할 수 없습니다.",
                details=[ErrorDetail(field="session_id", reason="CHAT_SESSION_CLOSED", rejected_value=str(session_id))],
            )

        _ensure_current_version(chat_session)

        await self._consent_gate.require_for_intake(user=user, purpose=ConsentPurpose.CHAT)

        medications = (
            await self._prescription_repo.get_version_medications(
                prescription_version_id=chat_session.prescription_version_id
            )
            if chat_session.prescription_version_id is not None
            else []
        )
        next_seq = await self._chat_repo.next_seq(session=chat_session)
        history: list[ChatHistoryPair] = []
        if self._history_context_enabled:
            history_candidates = await self._chat_repo.list_recent_completed_pairs(
                session=chat_session,
                before_message_seq=next_seq,
                candidate_limit=HISTORY_CANDIDATE_SCAN_LIMIT,
            )
            history = self._select_history(history_candidates)
        user_message = await self._chat_repo.create_message(
            session=chat_session,
            message_seq=next_seq,
            role=ModelChatRole.USER,
            content=request.content,
            generation_status=ChatGenerationStatus.NOT_APPLICABLE,
        )

        assistant_message = await self._chat_repo.create_message(
            session=chat_session,
            message_seq=next_seq + 1,
            role=ModelChatRole.ASSISTANT,
            content=None,
            generation_status=ChatGenerationStatus.PENDING,
        )

        chat_input = ChatReplyInput(
            prescription_id=chat_session.prescription_id,
            medications=[
                ChatMedicationInput(
                    medication_name=medication.medication_name,
                    dose_value=medication.dose_value,
                    dose_unit=medication.dose_unit,
                    frequency_per_day=medication.frequency_per_day,
                    timing_text=medication.timing_text,
                    duration_days=medication.duration_days,
                    strength_text=medication.strength_text,
                )
                for medication in medications
            ],
            content=request.content,
            history=history,
        )

        assistant_message = await self._chat_repo.mark_generating(assistant_message)

        failure_metadata: tuple[str, str] | None = None
        api_error: ApiError | None = None
        result = None
        validated_citations: list[ChatVerifiedCitation] | None = None
        try:
            _ensure_reply_input_allowed(chat_session, chat_input)
            result = await self._engine.reply(chat_input)
            validated_citations = _validate_verified_citations(result.citations)
        except ChatTimeoutError:
            failure_metadata = ("OPENAI_API_TIMEOUT", _TIMEOUT_ERROR_MESSAGE)
            api_error = ApiError(
                status_code=504,
                code="GATEWAY_TIMEOUT",
                message="외부 처리 시간이 초과되었습니다. 다시 시도해 주세요.",
                details=[ErrorDetail(field="openai_api", reason="OPENAI_API_TIMEOUT")],
            )
        except ChatServiceUnavailableError:
            failure_metadata = ("OPENAI_API_ERROR", _UNAVAILABLE_ERROR_MESSAGE)
            api_error = ApiError(
                status_code=503,
                code="SERVICE_UNAVAILABLE",
                message="현재 서비스를 사용할 수 없습니다. 잠시 후 다시 시도해 주세요.",
                details=[ErrorDetail(field="openai_api", reason="OPENAI_API_ERROR")],
            )
        except ChatGenerationFailedError:
            failure_metadata = ("OPENAI_RESPONSE_PROCESSING_FAILED", _GENERATION_FAILED_ERROR_MESSAGE)
            api_error = ApiError(
                status_code=500,
                code="AI_RESPONSE_FAILED",
                message="AI 답변 생성에 실패했습니다.",
                details=[ErrorDetail(field="assistant_message", reason="OPENAI_RESPONSE_PROCESSING_FAILED")],
            )
        except Exception:
            failure_metadata = ("OPENAI_RESPONSE_PROCESSING_FAILED", _GENERATION_FAILED_ERROR_MESSAGE)
            api_error = ApiError(
                status_code=500,
                code="AI_RESPONSE_FAILED",
                message="AI 답변 생성에 실패했습니다.",
                details=[ErrorDetail(field="assistant_message", reason="OPENAI_RESPONSE_PROCESSING_FAILED")],
            )

        if failure_metadata is not None and api_error is not None:
            error_code, error_message = failure_metadata
            await self._chat_repo.commit_failed_message_pair(
                assistant_message,
                error_code=error_code,
                error_message=error_message,
                completed_at=datetime.now(UTC),
            )
            raise api_error

        assert result is not None
        completed_at = datetime.now(UTC)
        await self._reject_stale_generation(
            chat_session=chat_session,
            assistant_message=assistant_message,
            completed_at=completed_at,
        )
        if validated_citations:
            await self._chat_repo.create_citations(
                message_id=assistant_message.id,
                citations=validated_citations,
            )
        assistant_message = await self._chat_repo.mark_completed(
            assistant_message,
            content=result.content,
            model_name=result.model_name,
            prompt_version=result.prompt_version,
            completed_at=completed_at,
        )
        await self._chat_repo.update_last_message_at(chat_session, last_message_at=completed_at)

        return SendChatMessageData(
            user_message_id=user_message.id,
            assistant_message_id=assistant_message.id,
            session_id=chat_session.id,
            generation_status=str(assistant_message.generation_status),
            content=assistant_message.content,
            model_name=assistant_message.model_name,
            prompt_version=assistant_message.prompt_version,
            created_at=assistant_message.created_at,
            completed_at=assistant_message.completed_at,
            citations=(
                None
                if validated_citations is None
                else [_to_citation_item(citation) for citation in validated_citations]
            ),
        )
