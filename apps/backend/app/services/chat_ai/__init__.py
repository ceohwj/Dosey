from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.services.chat_ai.client import ChatProvider, OpenAIResponsesClient
from app.services.chat_ai.generator import ChatGenerator
from app.services.chat_ai.schemas import (
    ChatGenerationInput,
    ChatGenerationResult,
    ChatHistoryItem,
)


@dataclass(frozen=True)
class ChatMedicationInput:
    medication_name: str
    dose_value: Decimal | None
    dose_unit: str | None
    frequency_per_day: int | None
    timing_text: str | None
    duration_days: int | None
    strength_text: str | None = None


@dataclass(frozen=True)
class ChatHistoryPair:
    question: str
    answer: str


@dataclass(frozen=True)
class ChatReplyInput:
    prescription_id: UUID | None
    medications: list[ChatMedicationInput]
    content: str
    history: list[ChatHistoryPair] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ChatVerifiedCitation:
    claim_key: str
    claim_text: str
    claim_kind: str
    verdict: str
    source_code: str
    source_version: str
    locator: str
    display_order: int
    knowledge_chunk_id: UUID | None = None
    content_sha256: str | None = None
    cited_text: str | None = None


@dataclass(frozen=True)
class ChatReplyOutput:
    content: str
    model_name: str
    prompt_version: str
    citations: list[ChatVerifiedCitation] | None = None


class ChatServiceUnavailableError(Exception):
    """챗봇 LLM 호출 자체가 실패했을 때 발생합니다. (-> 503 SERVICE_UNAVAILABLE)"""


class ChatTimeoutError(Exception):
    """챗봇 응답 대기 시간이 초과됐을 때 발생합니다. (-> 504 GATEWAY_TIMEOUT)"""


class ChatGenerationFailedError(Exception):
    """입력 검증·설정·응답 처리 실패를 Backend의 안전한 500 흐름으로 전달한다."""


class ChatEngine(Protocol):
    async def reply(self, chat_input: ChatReplyInput) -> ChatReplyOutput: ...


__all__ = [
    "ChatEngine",
    "ChatGenerationFailedError",
    "ChatGenerationInput",
    "ChatGenerationResult",
    "ChatGenerator",
    "ChatHistoryItem",
    "ChatHistoryPair",
    "ChatMedicationInput",
    "ChatProvider",
    "ChatReplyInput",
    "ChatReplyOutput",
    "ChatServiceUnavailableError",
    "ChatTimeoutError",
    "ChatVerifiedCitation",
    "OpenAIResponsesClient",
]
