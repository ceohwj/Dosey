"""Unit tests for OpenAILlmReranker (2nd-stage evidence reranker)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast

from openai import AsyncOpenAI

from app.core.chat_citation_reranker import (
    OpenAILlmReranker,
    RerankCandidate,
)


def _sample_candidates() -> list[RerankCandidate]:
    return [
        RerankCandidate(
            index=10,
            title="가상혈압정5밀리그람",
            section_code="NB",
            chunk_text="신장애 환자에서 어지러움이 나타날 수 있으므로 주의한다.",
            stage1_rank=1,
            aliases=("가상혈압정",),
        ),
        RerankCandidate(
            index=11,
            title="가상혈압정5밀리그람",
            section_code="UD",
            chunk_text="성인은 1일 1회 1정을 식사와 관계없이 복용한다.",
            stage1_rank=2,
            aliases=("가상혈압정",),
        ),
        RerankCandidate(
            index=12,
            title="가상혈압정5밀리그람",
            section_code="NB",
            chunk_text="자몽주스와 함께 복용하면 혈중 농도가 증가할 수 있어 병용을 피한다.",
            stage1_rank=3,
            aliases=("가상혈압정",),
        ),
    ]


async def test_openai_llm_reranker_reorders_and_sanitizes_response() -> None:
    candidates = _sample_candidates()

    class _FakeResponses:
        async def create(self, **kwargs: Any) -> Any:
            assert kwargs["text"]["format"]["strict"] is True
            return SimpleNamespace(
                output_text='{"ranked_indices": [2, 99, 2, 0]}',
                usage=SimpleNamespace(input_tokens=120, output_tokens=15, total_tokens=135),
            )

    client = cast(AsyncOpenAI, SimpleNamespace(responses=_FakeResponses()))
    reranker = OpenAILlmReranker(client, max_candidates=15)

    order = await reranker.rerank("가상혈압정 자몽주스 같이 먹어도 돼?", candidates, top_k=3)
    assert order == [12, 10, 11]
    assert reranker.last_usage is not None
    assert reranker.last_usage.fallback_used is False
    assert reranker.last_usage.total_tokens == 135


async def test_openai_llm_reranker_skips_api_for_single_candidate() -> None:
    called = False

    class _UnexpectedResponses:
        async def create(self, **kwargs: Any) -> Any:
            del kwargs
            nonlocal called
            called = True
            return SimpleNamespace(output_text='{"ranked_indices": [0]}')

    reranker = OpenAILlmReranker(cast(AsyncOpenAI, SimpleNamespace(responses=_UnexpectedResponses())))
    order = await reranker.rerank("질문", [_sample_candidates()[0]], top_k=1)
    assert order == [10]
    assert called is False


async def test_openai_llm_reranker_falls_back_on_timeout_and_error() -> None:
    candidates = _sample_candidates()

    class _SlowResponses:
        async def create(self, **kwargs: Any) -> Any:
            del kwargs
            await asyncio.sleep(0.2)
            return SimpleNamespace(output_text='{"ranked_indices": [2, 1, 0]}')

    timeout_reranker = OpenAILlmReranker(
        cast(AsyncOpenAI, SimpleNamespace(responses=_SlowResponses())),
        timeout_seconds=0.01,
    )
    timeout_order = await timeout_reranker.rerank("가상혈압정 복용법", candidates, top_k=3)
    assert timeout_order == [10, 11, 12]
    assert timeout_reranker.last_usage is not None
    assert timeout_reranker.last_usage.timed_out is True
    assert timeout_reranker.last_usage.fallback_used is True

    class _ErrorResponses:
        async def create(self, **kwargs: Any) -> Any:
            del kwargs
            raise RuntimeError("upstream unavailable")

    error_reranker = OpenAILlmReranker(cast(AsyncOpenAI, SimpleNamespace(responses=_ErrorResponses())))
    error_order = await error_reranker.rerank("가상혈압정 복용법", candidates, top_k=3)
    assert error_order == [10, 11, 12]
    assert error_reranker.last_usage is not None
    assert error_reranker.last_usage.timed_out is False
    assert error_reranker.last_usage.fallback_used is True
