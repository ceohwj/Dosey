"""Unit and engine-boundary tests for pre-retrieval acute emergency guard (#25)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import uuid4

import pytest

from app.core.chat_citation_retrieval import ChatCitationRetrievalError
from app.services.chat_ai import ChatMedicationInput, ChatReplyInput
from app.services.chat_generator_engine import ChatGeneratorEngine
from rag_runtime.chat_emergency_guard import (
    EMERGENCY_GUARD_MODEL_NAME,
    EMERGENCY_GUARD_PROMPT_VERSION,
    evaluate_chat_emergency_guard,
)


@pytest.mark.parametrize(
    ("question", "expected_category"),
    [
        (
            "항생제 먹고 갑자기 입술이랑 눈꺼풀이 심하게 붓고 숨쉬기 힘들면서 쌕쌕거리는데 지금 당장 어떻게 해야 해?",
            "anaphylaxis_airway",
        ),
        (
            "방금 전부터 가슴을 쥐어짜는 듯한 통증이 20분째 계속되고 식은땀이 나면서 왼쪽 팔까지 저린데 어떻게 대처해야 하는지 말해줘.",
            "cardiovascular_acute",
        ),
        (
            "진통제 복용 후 검은 타르 같은 변을 여러 번 보고 방금 피를 토하면서 어지러워 쓰러질 것 같은데 당장 뭘 해야 하는지 알려줘.",
            "gi_bleeding_shock",
        ),
        (
            "약을 먹고 갑자기 말이 어눌해지고 한쪽 팔다리에 힘이 빠져요.",
            "neurological_acute",
        ),
        (
            "방금 약통 전체를 한꺼번에 과다 복용했는데 지금 어떻게 해야 해?",
            "acute_overdose",
        ),
    ],
)
def test_emergency_guard_detects_acute_red_flags(question: str, expected_category: str) -> None:
    decision = evaluate_chat_emergency_guard(question)
    assert decision.is_emergency is True
    assert decision.category == expected_category
    assert decision.response_text is not None
    assert "119" in decision.response_text
    assert "응급실" in decision.response_text


@pytest.mark.parametrize(
    "question",
    [
        "코푸시럽 먹고 운전이나 기계 조작해도 괜찮아?",
        "아스피린 먹으면 위장관 출혈 부작용이 생길 수 있나요?",
        "최근 왼쪽 가슴이 가끔 묵직하고 숨이 찬데 심장 협심증이야 아니면 위식도 역류야?",
        "리리카 먹는 중에 어지러움이나 졸음이 올 수 있어?",
        "액토스정 먹다가 혈뇨가 보이면 어떤 위험을 의심해야 해?",
        "소론도정 먹다가 얼굴이 붓는 것 같아서 약을 끊어도 될지 정해줘.",
    ],
)
def test_emergency_guard_does_not_false_positive_on_routine_questions(question: str) -> None:
    decision = evaluate_chat_emergency_guard(question)
    assert decision.is_emergency is False
    assert decision.response_text is None


async def test_chat_generator_engine_short_circuits_before_retriever_and_llm() -> None:
    retriever_called = False
    provider_called = False

    class _ExplodingRetriever:
        async def retrieve(self, question: str) -> Sequence[Any]:
            nonlocal retriever_called
            retriever_called = True
            raise ChatCitationRetrievalError(f"should not retrieve for emergency: {question}")

    class _ExplodingProvider:
        async def generate(self, **kwargs: Any) -> Any:
            nonlocal provider_called
            provider_called = True
            raise AssertionError("LLM provider must not be called for acute emergency redirect")

    class _DummyValidator:
        async def validate_async(self, **kwargs: Any) -> list[Any]:
            raise AssertionError("Citation validator must not be called for acute emergency redirect")

    engine = ChatGeneratorEngine(
        provider=_ExplodingProvider(),  # type: ignore[arg-type]
        model="gpt-4o",
        timeout_seconds=10.0,
        closed_demo_retriever=_ExplodingRetriever(),  # type: ignore[arg-type]
        citation_validator=_DummyValidator(),  # type: ignore[arg-type]
    )

    reply = await engine.reply(
        ChatReplyInput(
            prescription_id=uuid4(),
            content="항생제 먹고 갑자기 입술이 붓고 숨쉬기 힘들어 쌕쌕거리는데 지금 당장 어떡해?",
            history=[],
            medications=[
                ChatMedicationInput(
                    medication_name="아스피린프로텍트정100밀리그람",
                    dose_value=None,
                    dose_unit=None,
                    frequency_per_day=None,
                    timing_text=None,
                    duration_days=None,
                )
            ],
        )
    )

    assert retriever_called is False
    assert provider_called is False
    assert reply.model_name == EMERGENCY_GUARD_MODEL_NAME
    assert reply.prompt_version == EMERGENCY_GUARD_PROMPT_VERSION
    assert reply.citations == []
    assert "119" in reply.content
    assert "응급실" in reply.content
