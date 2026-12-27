from collections.abc import Generator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from uuid import UUID, uuid4

import pytest

from app.core.errors import ApiError
from app.dtos.chat import SendChatMessageRequest
from app.models.chat import ChatGenerationStatus, ChatRole, ChatSessionStatus
from app.models.user_consents import ConsentPurpose
from app.services.chat import ChatService
from app.services.chat_ai import (
    ChatGenerationFailedError,
    ChatReplyInput,
    ChatReplyOutput,
    ChatServiceUnavailableError,
    ChatTimeoutError,
)


@pytest.fixture(scope="session", autouse=True)
def initialize_database() -> Generator[None]:
    yield


@pytest.fixture(autouse=True)
def isolate_database() -> Generator[None]:
    yield


class RecordingEngine:
    def __init__(self, *, result: ChatReplyOutput | None = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.inputs: list[ChatReplyInput] = []
        self.events: list[str] | None = None

    async def reply(self, chat_input: ChatReplyInput) -> ChatReplyOutput:
        self.inputs.append(chat_input)
        if self.events is not None:
            self.events.append("engine.reply")
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class RecordingConsentGate:
    def __init__(self, events: list[str], *, error: ApiError | None = None) -> None:
        self.events = events
        self.error = error
        self.calls: list[tuple[object, ConsentPurpose]] = []

    async def require_for_intake(self, *, user: object, purpose: ConsentPurpose) -> None:
        self.events.append("consent.require." + purpose.value)
        self.calls.append((user, purpose))
        if self.error is not None:
            raise self.error


class RecordingPrescriptionRepository:
    def __init__(self, medications: Sequence[object], events: list[str]) -> None:
        self.medications = medications
        self.events = events

    async def get_version_medications(self, *, prescription_version_id: object) -> Sequence[object]:
        self.events.append("prescription.get_version_medications")
        return self.medications


class RecordingChatRepository:
    def __init__(
        self,
        session: object | None,
        events: list[str],
        *,
        recent_pairs: list[tuple[SimpleNamespace, SimpleNamespace]] | None = None,
        session_pairs: dict[object, list[tuple[SimpleNamespace, SimpleNamespace]]] | None = None,
        commit_error: Exception | None = None,
        current_version_at_completion: bool = True,
    ) -> None:
        self.owned_session = session
        self.events = events
        self.commit_error = commit_error
        self.recent_pairs = recent_pairs or []
        self.session_pairs = session_pairs
        self.messages: list[SimpleNamespace] = []
        self.created_snapshots: list[tuple[int, object, object, object]] = []
        self.state_transitions: list[tuple[int, ChatGenerationStatus]] = []
        self.commits = 0
        self.current_version_at_completion = current_version_at_completion

    async def get_session_owned_for_update(self, *, session_id: object, user_id: object) -> object | None:
        self.events.append("chat.lock_owned")
        if isinstance(self.owned_session, dict):
            return self.owned_session.get(session_id)
        return self.owned_session

    async def next_seq(self, *, session: object) -> int:
        self.events.append("chat.next_seq")
        return 7

    async def list_recent_completed_pairs(
        self,
        *,
        session: object,
        before_message_seq: int,
        candidate_limit: int,
    ) -> list[tuple[SimpleNamespace, SimpleNamespace]]:
        self.events.append("chat.list_recent_completed_pairs")
        assert before_message_seq == 7
        assert candidate_limit == 30
        if self.session_pairs is not None:
            session_id = getattr(session, "id", session)
            return self.session_pairs.get(session_id, [])[:candidate_limit]
        return self.recent_pairs[:candidate_limit]

    async def create_message(self, **kwargs: object) -> SimpleNamespace:
        role = kwargs["role"]
        session = cast(SimpleNamespace, kwargs["session"])
        self.events.append(f"chat.create.{role}")
        message = SimpleNamespace(
            id=uuid4(),
            session_id=session.id,
            message_seq=kwargs["message_seq"],
            role=role,
            content=kwargs["content"],
            generation_status=kwargs["generation_status"],
            model_name=None,
            prompt_version=None,
            error_code=None,
            error_message=None,
            created_at=datetime(2026, 8, 20, tzinfo=UTC),
            completed_at=None,
        )
        self.messages.append(message)
        self.created_snapshots.append((message.message_seq, message.role, message.generation_status, message.content))
        return message

    async def mark_generating(self, message: SimpleNamespace) -> SimpleNamespace:
        self.events.append("chat.mark_generating")
        message.generation_status = ChatGenerationStatus.GENERATING
        self.state_transitions.append((message.message_seq, message.generation_status))
        return message

    async def lock_if_current_version(self, *, chat_session: object) -> bool:
        del chat_session
        self.events.append("chat.lock_if_current_version")
        return self.current_version_at_completion

    async def mark_completed(self, message: SimpleNamespace, **kwargs: object) -> SimpleNamespace:
        self.events.append("chat.mark_completed")
        message.content = kwargs["content"]
        message.model_name = kwargs["model_name"]
        message.prompt_version = kwargs["prompt_version"]
        message.completed_at = kwargs["completed_at"]
        message.generation_status = ChatGenerationStatus.COMPLETED
        return message

    async def update_last_message_at(self, session: SimpleNamespace, *, last_message_at: datetime) -> object:
        self.events.append("chat.update_last_message_at")
        session.last_message_at = last_message_at
        return session

    async def commit_failed_message_pair(self, message: SimpleNamespace, **kwargs: object) -> SimpleNamespace:
        self.events.append("chat.commit_failed_message_pair")
        self.commits += 1
        if self.commit_error is not None:
            raise self.commit_error
        message.generation_status = ChatGenerationStatus.FAILED
        message.error_code = kwargs["error_code"]
        message.error_message = kwargs["error_message"]
        message.completed_at = kwargs["completed_at"]
        return message


def _service_fixture(
    *,
    engine: RecordingEngine,
    status: ChatSessionStatus = ChatSessionStatus.ACTIVE,
    owned: bool = True,
    commit_error: Exception | None = None,
    history_context_enabled: bool = False,
    recent_pairs: list[tuple[SimpleNamespace, SimpleNamespace]] | None = None,
    current_version_at_completion: bool = True,
    consent_error: ApiError | None = None,
) -> tuple[ChatService, RecordingChatRepository, list[str], SimpleNamespace]:
    events: list[str] = []
    chat_session = SimpleNamespace(
        id=uuid4(),
        prescription_id=uuid4(),
        prescription_version_id=uuid4(),
        session_status=status,
        last_message_at=datetime(2026, 8, 19, tzinfo=UTC),
    )
    chat_session.prescription = SimpleNamespace(active_version_id=chat_session.prescription_version_id)
    medications = [
        SimpleNamespace(
            medication_name="첫 번째 합성약",
            strength_text="100mg",
            dose_value=Decimal("0.123"),
            dose_unit="mg",
            frequency_per_day=2,
            timing_text="식후",
            duration_days=9,
        ),
        SimpleNamespace(
            medication_name="두 번째 합성약",
            strength_text=None,
            dose_value=None,
            dose_unit=None,
            frequency_per_day=None,
            timing_text=None,
            duration_days=None,
        ),
    ]
    chat_repo = RecordingChatRepository(
        chat_session if owned else None,
        events,
        recent_pairs=recent_pairs,
        commit_error=commit_error,
        current_version_at_completion=current_version_at_completion,
    )
    prescription_repo = RecordingPrescriptionRepository(medications, events)
    consent_gate = RecordingConsentGate(events, error=consent_error)
    engine.events = events
    return (
        ChatService(
            prescription_repo,  # type: ignore[arg-type]
            chat_repo,  # type: ignore[arg-type]
            engine,
            consent_gate,  # type: ignore[arg-type]
            history_context_enabled=history_context_enabled,
        ),
        chat_repo,
        events,
        chat_session,
    )  # type: ignore[arg-type]


def _history_pair(sequence: int, question: str, answer: str) -> tuple[SimpleNamespace, SimpleNamespace]:
    return (
        SimpleNamespace(message_seq=sequence, content=question),
        SimpleNamespace(message_seq=sequence + 1, content=answer),
    )


async def test_send_message_locks_then_preserves_ordered_medication_fields_and_completes_pair() -> None:
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, chat_repo, events, chat_session = _service_fixture(engine=engine)
    user = SimpleNamespace(id=uuid4())

    result = await service.send_message(
        user=user,  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="합성 질문"),
    )

    assert events == [
        "chat.lock_owned",
        "consent.require.CHAT",
        "prescription.get_version_medications",
        "chat.next_seq",
        f"chat.create.{ChatRole.USER}",
        f"chat.create.{ChatRole.ASSISTANT}",
        "chat.mark_generating",
        "engine.reply",
        "chat.lock_if_current_version",
        "chat.mark_completed",
        "chat.update_last_message_at",
    ]
    assert chat_repo.created_snapshots == [
        (7, ChatRole.USER, ChatGenerationStatus.NOT_APPLICABLE, "합성 질문"),
        (8, ChatRole.ASSISTANT, ChatGenerationStatus.PENDING, None),
    ]
    assert chat_repo.state_transitions == [(8, ChatGenerationStatus.GENERATING)]
    assert chat_repo.messages[1].generation_status == ChatGenerationStatus.COMPLETED
    first_medication, second_medication = engine.inputs[0].medications
    assert (
        first_medication.medication_name,
        first_medication.strength_text,
        first_medication.dose_value,
        first_medication.dose_unit,
        first_medication.frequency_per_day,
        first_medication.timing_text,
        first_medication.duration_days,
    ) == ("첫 번째 합성약", "100mg", Decimal("0.123"), "mg", 2, "식후", 9)
    assert isinstance(first_medication.dose_value, Decimal)
    assert (
        second_medication.medication_name,
        second_medication.strength_text,
        second_medication.dose_value,
        second_medication.dose_unit,
        second_medication.frequency_per_day,
        second_medication.timing_text,
        second_medication.duration_days,
    ) == ("두 번째 합성약", None, None, None, None, None, None)
    assert [item.medication_name for item in engine.inputs[0].medications] == ["첫 번째 합성약", "두 번째 합성약"]
    assert result.content == "안전한 합성 답변"
    assert result.model_name == "model-id"
    assert result.prompt_version == "chat-prompt-v2"
    assert result.completed_at == chat_session.last_message_at
    assert engine.inputs[0].history == []


async def test_send_message_rejects_generated_result_when_prescription_version_changes() -> None:
    engine = RecordingEngine(
        result=ChatReplyOutput(content="폐기할 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, chat_repo, events, chat_session = _service_fixture(
        engine=engine,
        current_version_at_completion=False,
    )

    with pytest.raises(ApiError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="정정과 경합하는 질문"),
        )

    assert captured.value.code == "PRESCRIPTION_VERSION_CONFLICT"
    assert [(detail.field, detail.reason) for detail in captured.value.details] == [
        ("session_id", "ACTIVE_VERSION_MISMATCH")
    ]
    assert events[-3:] == ["engine.reply", "chat.lock_if_current_version", "chat.commit_failed_message_pair"]
    assert chat_repo.commits == 1
    assistant = chat_repo.messages[1]
    assert assistant.generation_status == ChatGenerationStatus.FAILED
    assert assistant.error_code == "PRESCRIPTION_VERSION_STALE"
    assert (assistant.content, assistant.model_name, assistant.prompt_version) == (None, None, None)


@pytest.mark.parametrize("pair_count", [0, 1, 3, 4])
async def test_history_context_selects_up_to_three_latest_pairs_and_orders_them_chronologically(
    pair_count: int,
) -> None:
    pairs = [
        _history_pair(index * 2 + 1, f"과거 질문 {index}", f"과거 답변 {index}")
        for index in reversed(range(pair_count))
    ]
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, _, events, chat_session = _service_fixture(
        engine=engine,
        history_context_enabled=True,
        recent_pairs=pairs,
    )

    await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="현재 질문"),
    )

    expected_indexes = list(range(max(0, pair_count - 3), pair_count))
    assert [(item.question, item.answer) for item in engine.inputs[0].history] == [
        (f"과거 질문 {index}", f"과거 답변 {index}") for index in expected_indexes
    ]
    assert all(item.question != "현재 질문" for item in engine.inputs[0].history)
    assert events.index("chat.list_recent_completed_pairs") < events.index(f"chat.create.{ChatRole.USER}")


async def test_history_context_skips_invalid_pair_and_backfills_with_older_valid_pair() -> None:
    pairs = [
        _history_pair(9, "최신 질문", "최신 답변"),
        _history_pair(7, "숨김\u200b질문", "제외할 답변"),
        _history_pair(5, "중간 질문", "중간 답변"),
        _history_pair(3, "오래된 질문", "오래된 답변"),
    ]
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, _, _, chat_session = _service_fixture(
        engine=engine,
        history_context_enabled=True,
        recent_pairs=pairs,
    )

    await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="현재 질문"),
    )

    assert [(item.question, item.answer) for item in engine.inputs[0].history] == [
        ("오래된 질문", "오래된 답변"),
        ("중간 질문", "중간 답변"),
        ("최신 질문", "최신 답변"),
    ]


async def test_history_context_stops_when_next_valid_pair_exceeds_total_character_budget() -> None:
    pairs = [
        _history_pair(5, "가" * 2000, "나" * 9000),
        _history_pair(3, "다" * 1000, "라" * 1000),
        _history_pair(1, "더 오래된 질문", "더 오래된 답변"),
    ]
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, _, _, chat_session = _service_fixture(
        engine=engine,
        history_context_enabled=True,
        recent_pairs=pairs,
    )

    await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="현재 질문"),
    )

    assert [(item.question, item.answer) for item in engine.inputs[0].history] == [("가" * 2000, "나" * 9000)]


async def test_history_context_delivers_two_completed_pairs_oldest_first() -> None:
    # 검증 책임: service가 주어진 완료 pair 2개를 오래된 순으로 그대로 전달하는지.
    #
    # Issue #293 의 재현 절차(약물 A -> 다른 주제 -> 약물명 생략 후속 질문)에서
    # 완료 pair 가 2개뿐이라 3쌍 제한에도 12,000자 예산에도 걸리지 않는다는 사실을
    # 함께 고정합니다. 다만 두 번째 질문의 "약"은 앞선 약물을 가리킬 수도 있어
    # 이 테스트가 주제 전환이나 대상 식별 능력을 검증하는 것은 아닙니다.
    # 최신 subject 와 이전 subject 를 구분하는 판별은 LLM 평가 축의 책임이며
    # evals/generation/chat-v2-history-eval-v2.json 의
    #   followup-earlier-subject-over-latest
    # 케이스가 담당합니다.
    #
    # FAILED·GENERATING pair 배제 역시 fake repository 가 아니라 실제 쿼리의 책임이며
    # test_chat_repository.py::
    #   test_list_recent_completed_pairs_returns_only_latest_complete_consecutive_pairs_from_same_session
    # 이 실제 PostgreSQL 에서 고정합니다.
    pairs = [
        _history_pair(3, "약은 어디에 보관하나요?", "직사광선을 피해 실온 보관하세요."),
        _history_pair(1, "합성의약품 알파는 언제 먹나요?", "아침 식후로 확인됩니다."),
    ]
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, _, _, chat_session = _service_fixture(
        engine=engine,
        history_context_enabled=True,
        recent_pairs=pairs,
    )

    await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="아까 그 약은 식전에 먹어도 되나요?"),
    )

    history = engine.inputs[0].history
    assert [(item.question, item.answer) for item in history] == [
        ("합성의약품 알파는 언제 먹나요?", "아침 식후로 확인됩니다."),
        ("약은 어디에 보관하나요?", "직사광선을 피해 실온 보관하세요."),
    ]
    assert "합성의약품 알파" in history[0].question


async def test_history_context_includes_same_session_history() -> None:
    session_pair = _history_pair(1, "세션 A 첫 질문", "세션 A 첫 답변")
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    service, _, _, chat_session = _service_fixture(
        engine=engine,
        history_context_enabled=True,
        recent_pairs=[session_pair],
    )

    await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=chat_session.id,
        request=SendChatMessageRequest(content="세션 A 후속 질문"),
    )

    assert [(item.question, item.answer) for item in engine.inputs[0].history] == [("세션 A 첫 질문", "세션 A 첫 답변")]


async def test_history_context_excludes_other_session_history() -> None:
    session_a_id = uuid4()
    session_b_id = uuid4()
    user_id = uuid4()

    def _create_mock_session(sid: UUID) -> SimpleNamespace:
        p_version_id = uuid4()
        session = SimpleNamespace(
            id=sid,
            prescription_id=uuid4(),
            prescription_version_id=p_version_id,
            session_status=ChatSessionStatus.ACTIVE,
            last_message_at=datetime(2026, 8, 19, tzinfo=UTC),
        )
        session.prescription = SimpleNamespace(active_version_id=p_version_id)
        return session

    session_a = _create_mock_session(session_a_id)
    session_b = _create_mock_session(session_b_id)

    session_a_pairs = [_history_pair(1, "세션 A 첫 질문", "세션 A 첫 답변")]
    session_b_pairs: list[tuple[SimpleNamespace, SimpleNamespace]] = []

    events: list[str] = []
    chat_repo = RecordingChatRepository(
        {session_a_id: session_a, session_b_id: session_b},
        events,
        session_pairs={session_a_id: session_a_pairs, session_b_id: session_b_pairs},
    )
    medications = [
        SimpleNamespace(
            medication_name="합성약",
            strength_text="10mg",
            dose_value=Decimal("1"),
            dose_unit="정",
            frequency_per_day=1,
            timing_text="식후",
            duration_days=3,
        )
    ]
    prescription_repo = RecordingPrescriptionRepository(medications, events)
    consent_gate = RecordingConsentGate(events)
    engine = RecordingEngine(
        result=ChatReplyOutput(content="안전한 합성 답변", model_name="model-id", prompt_version="chat-prompt-v2")
    )
    engine.events = events

    service = ChatService(
        prescription_repo,  # type: ignore[arg-type]
        chat_repo,  # type: ignore[arg-type]
        engine,
        consent_gate,  # type: ignore[arg-type]
        history_context_enabled=True,
    )

    user = SimpleNamespace(id=user_id)

    # 1. Session B sends request: Session A's history must NOT be present (history is empty)
    await service.send_message(
        user=user,  # type: ignore[arg-type]
        session_id=session_b_id,
        request=SendChatMessageRequest(content="세션 B 첫 질문"),
    )
    assert engine.inputs[0].history == []

    # 2. Session A sends request: Session A's history must be present
    await service.send_message(
        user=user,  # type: ignore[arg-type]
        session_id=session_a_id,
        request=SendChatMessageRequest(content="세션 A 후속 질문"),
    )
    assert [(item.question, item.answer) for item in engine.inputs[1].history] == [("세션 A 첫 질문", "세션 A 첫 답변")]


@pytest.mark.parametrize(
    ("owned", "status", "expected_code"),
    [
        (False, ChatSessionStatus.ACTIVE, "CHAT_SESSION_NOT_FOUND"),
        (True, ChatSessionStatus.CLOSED, "CONFLICT"),
    ],
)
async def test_send_message_rejects_ownership_or_status_before_engine(
    owned: bool, status: ChatSessionStatus, expected_code: str
) -> None:
    engine = RecordingEngine(result=ChatReplyOutput(content="unused", model_name="unused", prompt_version="unused"))
    service, _, events, chat_session = _service_fixture(engine=engine, owned=owned, status=status)

    with pytest.raises(ApiError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="합성 질문"),
        )

    assert captured.value.code == expected_code
    assert events == ["chat.lock_owned"]
    assert engine.inputs == []


async def test_send_message_requires_chat_consent_before_message_or_engine_side_effects() -> None:
    engine = RecordingEngine(result=ChatReplyOutput(content="unused", model_name="unused", prompt_version="unused"))
    consent_error = ApiError(status_code=403, code="CONSENT_REQUIRED", message="처방전 처리 동의가 필요합니다.")
    service, chat_repo, events, chat_session = _service_fixture(engine=engine, consent_error=consent_error)

    with pytest.raises(ApiError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="동의 없는 합성 질문"),
        )

    assert captured.value is consent_error
    assert events == ["chat.lock_owned", "consent.require.CHAT"]
    assert chat_repo.messages == []
    assert chat_repo.created_snapshots == []
    assert engine.inputs == []


@pytest.mark.parametrize(
    ("engine_error", "status", "api_code", "field", "reason", "db_code", "db_message"),
    [
        (
            ChatTimeoutError("raw timeout"),
            504,
            "GATEWAY_TIMEOUT",
            "openai_api",
            "OPENAI_API_TIMEOUT",
            "OPENAI_API_TIMEOUT",
            "OpenAI 호출이 제한 시간 내에 완료되지 않았습니다.",
        ),
        (
            ChatServiceUnavailableError("raw unavailable"),
            503,
            "SERVICE_UNAVAILABLE",
            "openai_api",
            "OPENAI_API_ERROR",
            "OPENAI_API_ERROR",
            "OpenAI 서비스 호출에 실패했습니다.",
        ),
        (
            ChatGenerationFailedError("raw invalid response"),
            500,
            "AI_RESPONSE_FAILED",
            "assistant_message",
            "OPENAI_RESPONSE_PROCESSING_FAILED",
            "OPENAI_RESPONSE_PROCESSING_FAILED",
            "챗봇 응답 생성 처리 중 오류가 발생했습니다.",
        ),
        (
            RuntimeError("raw synthetic medical payload"),
            500,
            "AI_RESPONSE_FAILED",
            "assistant_message",
            "OPENAI_RESPONSE_PROCESSING_FAILED",
            "OPENAI_RESPONSE_PROCESSING_FAILED",
            "챗봇 응답 생성 처리 중 오류가 발생했습니다.",
        ),
    ],
)
async def test_send_message_commits_fixed_safe_failure_then_raises_detached_api_error(
    engine_error: Exception,
    status: int,
    api_code: str,
    field: str,
    reason: str,
    db_code: str,
    db_message: str,
) -> None:
    service, chat_repo, events, chat_session = _service_fixture(engine=RecordingEngine(error=engine_error))

    with pytest.raises(ApiError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="합성 질문"),
        )

    error = captured.value
    assistant = chat_repo.messages[1]
    assert (error.status_code, error.code) == (status, api_code)
    assert [(detail.field, detail.reason) for detail in error.details] == [(field, reason)]
    assert error.__cause__ is None
    assert error.__context__ is None
    assert events[-2:] == ["engine.reply", "chat.commit_failed_message_pair"]
    assert chat_repo.commits == 1
    assert (assistant.error_code, assistant.error_message) == (db_code, db_message)
    assert assistant.completed_at is not None
    assert (assistant.content, assistant.model_name, assistant.prompt_version) == (None, None, None)


async def test_failed_pair_persistence_error_chain_excludes_provider_error() -> None:
    provider_error = ChatTimeoutError("raw provider payload")
    persistence_error = RuntimeError("synthetic commit failure")
    service, chat_repo, _, chat_session = _service_fixture(
        engine=RecordingEngine(error=provider_error), commit_error=persistence_error
    )

    with pytest.raises(RuntimeError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="합성 질문"),
        )

    assert captured.value is persistence_error
    chain: list[BaseException] = []
    current: BaseException | None = captured.value
    while current is not None:
        chain.append(current)
        current = current.__cause__ or current.__context__
    assert provider_error not in chain


async def test_general_session_create_and_latest_lookup() -> None:
    events: list[str] = []
    created_at = datetime(2026, 12, 27, tzinfo=UTC)
    general_session = SimpleNamespace(
        id=uuid4(),
        prescription_id=None,
        prescription_version_id=None,
        session_status=ChatSessionStatus.ACTIVE,
        created_at=created_at,
    )

    class GeneralRepo(RecordingChatRepository):
        async def create_general_session(self, *, user: object) -> SimpleNamespace:
            self.events.append("chat.create_general_session")
            return general_session

        async def get_latest_general_session_owned(self, *, user_id: object) -> SimpleNamespace | None:
            self.events.append("chat.get_latest_general_session_owned")
            return cast(SimpleNamespace | None, self.owned_session)

    repo = GeneralRepo(None, events)
    service = ChatService(
        cast(object, RecordingPrescriptionRepository([], events)),  # type: ignore[arg-type]
        cast(object, repo),  # type: ignore[arg-type]
        RecordingEngine(),
        RecordingConsentGate(events),
    )

    with pytest.raises(ApiError) as missing:
        await service.get_latest_general_session(user=SimpleNamespace(id=uuid4()))  # type: ignore[arg-type]
    assert (missing.value.status_code, missing.value.code) == (404, "CHAT_SESSION_NOT_FOUND")

    created = await service.create_general_session(user=SimpleNamespace(id=uuid4(), name="합성 사용자"))  # type: ignore[arg-type]
    assert created.session_id == general_session.id
    assert created.prescription_id is None
    assert created.prescription_version_id is None

    repo.owned_session = general_session
    fetched = await service.get_latest_general_session(user=SimpleNamespace(id=uuid4()))  # type: ignore[arg-type]
    assert fetched.session_id == general_session.id
    assert fetched.prescription_id is None


async def test_send_message_on_general_session_skips_prescription_checks_and_keeps_consent() -> None:
    events: list[str] = []
    general_session = SimpleNamespace(
        id=uuid4(),
        prescription_id=None,
        prescription_version_id=None,
        prescription=None,
        session_status=ChatSessionStatus.ACTIVE,
        last_message_at=datetime(2026, 12, 27, tzinfo=UTC),
    )
    engine = RecordingEngine(
        result=ChatReplyOutput(
            content="일반 복약 답변",
            model_name="synthetic-model",
            prompt_version="chat-prompt-v6-general",
        )
    )
    engine.events = events
    repo = RecordingChatRepository(general_session, events)
    service = ChatService(
        cast(object, RecordingPrescriptionRepository([], events)),  # type: ignore[arg-type]
        cast(object, repo),  # type: ignore[arg-type]
        engine,
        RecordingConsentGate(events),
    )

    result = await service.send_message(
        user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
        session_id=general_session.id,
        request=SendChatMessageRequest(content="일반 복약 질문"),
    )

    assert result.content == "일반 복약 답변"
    assert result.prompt_version == "chat-prompt-v6-general"
    assert engine.inputs[0].prescription_id is None
    assert engine.inputs[0].medications == []
    assert "consent.require.CHAT" in events
    assert "prescription.get_version_medications" not in events
    assert "chat.lock_if_current_version" not in events

    consent_denied_service = ChatService(
        cast(object, RecordingPrescriptionRepository([], [])),  # type: ignore[arg-type]
        cast(object, RecordingChatRepository(general_session, [])),  # type: ignore[arg-type]
        RecordingEngine(),
        RecordingConsentGate([], error=ApiError(status_code=403, code="CONSENT_REQUIRED", message="동의 필요")),
    )
    with pytest.raises(ApiError) as denied:
        await consent_denied_service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=general_session.id,
            request=SendChatMessageRequest(content="일반 복약 질문"),
        )
    assert (denied.value.status_code, denied.value.code) == (403, "CONSENT_REQUIRED")

    closed_session = SimpleNamespace(**{**vars(general_session), "session_status": ChatSessionStatus.CLOSED})
    closed_service = ChatService(
        cast(object, RecordingPrescriptionRepository([], [])),  # type: ignore[arg-type]
        cast(object, RecordingChatRepository(closed_session, [])),  # type: ignore[arg-type]
        RecordingEngine(),
        RecordingConsentGate([]),
    )
    with pytest.raises(ApiError) as closed:
        await closed_service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=closed_session.id,
            request=SendChatMessageRequest(content="일반 복약 질문"),
        )
    assert (closed.value.status_code, closed.value.code) == (409, "CONFLICT")


async def test_job_status_chat_result_url_rejects_general_session_without_prescription() -> None:
    from app.services.job_status import JobStatusService

    chat_message = SimpleNamespace(
        session_id=uuid4(),
        session=SimpleNamespace(
            prescription=None,
            prescription_version_id=None,
        ),
    )
    chat_repo = SimpleNamespace(get_message_owned=lambda **_: _async_return(chat_message))

    async def _async_return(value: object) -> object:
        return value

    service = JobStatusService(
        job_repository=cast(object, None),  # type: ignore[arg-type]
        ocr_repository=cast(object, None),  # type: ignore[arg-type]
        guide_repository=cast(object, None),  # type: ignore[arg-type]
        chat_repository=cast(object, chat_repo),  # type: ignore[arg-type]
    )

    with pytest.raises(ApiError) as captured:
        await service._chat_result_url(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            job=SimpleNamespace(prescription_version_id=uuid4(), status="COMPLETED"),  # type: ignore[arg-type]
            domain_id=uuid4(),
        )
    assert (captured.value.status_code, captured.value.code) == (404, "AI_JOB_NOT_FOUND")


async def test_send_message_fails_closed_when_prescription_session_has_no_medications() -> None:
    events: list[str] = []
    chat_session = SimpleNamespace(
        id=uuid4(),
        prescription_id=uuid4(),
        prescription_version_id=uuid4(),
        session_status=ChatSessionStatus.ACTIVE,
        last_message_at=datetime(2026, 12, 27, tzinfo=UTC),
    )
    chat_session.prescription = SimpleNamespace(active_version_id=chat_session.prescription_version_id)
    engine = RecordingEngine()
    engine.events = events
    chat_repo = RecordingChatRepository(chat_session, events)
    service = ChatService(
        cast(object, RecordingPrescriptionRepository([], events)),  # type: ignore[arg-type]
        cast(object, chat_repo),  # type: ignore[arg-type]
        engine,
        RecordingConsentGate(events),
    )

    with pytest.raises(ApiError) as captured:
        await service.send_message(
            user=SimpleNamespace(id=uuid4()),  # type: ignore[arg-type]
            session_id=chat_session.id,
            request=SendChatMessageRequest(content="이 약은 언제 먹나요?"),
        )

    assert (captured.value.status_code, captured.value.code) == (500, "AI_RESPONSE_FAILED")
    assert engine.inputs == []
    assert chat_repo.commits == 1
    assert chat_repo.messages[1].error_code == "OPENAI_RESPONSE_PROCESSING_FAILED"
