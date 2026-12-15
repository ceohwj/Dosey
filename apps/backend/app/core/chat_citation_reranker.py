"""2nd-stage OpenAI LLM evidence reranker for App-DB Chat RAG.

Zero imports from `ai_worker` so Backend production code stays strictly within
`tests/contract/test_backend_ai_worker_import_boundary.py`.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from openai import AsyncOpenAI

DEFAULT_LLM_RERANK_MODEL = "gpt-4o-mini"
DEFAULT_MAX_RERANK_CANDIDATES = 15
DEFAULT_MAX_CANDIDATE_CHARS = 450
DEFAULT_LLM_TIMEOUT_SECONDS = 8.0

_WHITESPACE_RE = re.compile(r"\s+")

_SECTION_DISPLAY_NAMES: dict[str, str] = {
    "EE": "효능·효과",
    "UD": "용법·용량",
    "NB": "사용상의 주의사항",
}

_RERANK_TEXT_FORMAT: dict[str, Any] = {
    "format": {
        "type": "json_schema",
        "name": "evidence_rerank_result",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "has_relevant_evidence": {"type": "boolean"},
                "ranked_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
            },
            "required": ["has_relevant_evidence", "ranked_indices"],
            "additionalProperties": False,
        },
    }
}

_LLM_RERANK_INSTRUCTIONS = (
    "You are a Korean medication-guidance evidence reranker for MFDS(식약처) drug leaflets. "
    "Given a user question and numbered evidence candidates (`id` from 0), decide whether any candidate "
    "actually addresses the asked medication, active ingredient, or clinical topic. "
    "Set `has_relevant_evidence` to false and return an empty `ranked_indices` list ONLY when the question "
    "asks about an unlisted medication, dietary supplement(영양제·건강기능식품), or non-medical topic that "
    "NONE of the candidates match (i.e., candidates are about completely unrelated drugs). "
    "If any candidate matches the queried drug, colloquial name, ingredient, or symptom, set "
    "`has_relevant_evidence` to true and return `ranked_indices` ordered from most directly relevant to least relevant. "
    "Prefer candidates whose section (`효능·효과`, `용법·용량`, `사용상의 주의사항`) and body directly address "
    "the user's specific condition, food/drug interaction, dosing schedule, or precaution. "
    "Include valid candidate integer IDs without duplicates."
)


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    """Normalized stage-1 evidence candidate passed to a 2nd-stage reranker."""

    index: int
    title: str
    section_code: str
    chunk_text: str
    stage1_rank: int
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RerankUsage:
    """Recorded metrics from the most recent LLM rerank call."""

    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_ms: float
    timed_out: bool
    fallback_used: bool


class ChatEvidenceRerankerProtocol(Protocol):
    async def rerank(
        self,
        question: str,
        candidates: Sequence[RerankCandidate],
        *,
        top_k: int,
    ) -> list[int]: ...


def _normalize(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


class OpenAILlmReranker:
    """Fail-safe OpenAI `gpt-4o-mini` structured-JSON reranker."""

    def __init__(
        self,
        openai_client: AsyncOpenAI,
        *,
        model: str = DEFAULT_LLM_RERANK_MODEL,
        max_candidates: int = DEFAULT_MAX_RERANK_CANDIDATES,
        max_chars_per_candidate: int = DEFAULT_MAX_CANDIDATE_CHARS,
        timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS,
    ) -> None:
        self._client = openai_client
        self._model = model
        self._max_candidates = max_candidates
        self._max_chars_per_candidate = max_chars_per_candidate
        self._timeout_seconds = timeout_seconds
        self.last_usage: RerankUsage | None = None
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.call_count = 0
        self.fallback_count = 0

    def _build_payload(self, question: str, ordered: Sequence[RerankCandidate]) -> str:
        items = []
        for pos, cand in enumerate(ordered):
            section_name = _SECTION_DISPLAY_NAMES.get(cand.section_code.upper(), cand.section_code or "본문")
            snippet = _normalize(cand.chunk_text)[: self._max_chars_per_candidate]
            items.append(
                {
                    "id": pos,
                    "title": cand.title,
                    "section": section_name,
                    "text": snippet,
                }
            )
        return json.dumps({"question": _normalize(question), "candidates": items}, ensure_ascii=False)

    @staticmethod
    def _sanitize_order(raw_indices: Any, ordered: Sequence[RerankCandidate]) -> list[int]:
        if not isinstance(raw_indices, list):
            raise ValueError("ranked_indices must be a list")
        seen: set[int] = set()
        resolved: list[int] = []
        limit = len(ordered)
        for item in raw_indices:
            if type(item) is int and 0 <= item < limit and item not in seen:
                seen.add(item)
                resolved.append(ordered[item].index)
        for pos, cand in enumerate(ordered):
            if pos not in seen:
                resolved.append(cand.index)
        return resolved

    def _record_usage(
        self,
        *,
        latency_ms: float,
        timed_out: bool,
        fallback_used: bool,
        response: Any = None,
    ) -> None:
        usage = getattr(response, "usage", None)
        in_tok = int(getattr(usage, "input_tokens", 0) or 0)
        out_tok = int(getattr(usage, "output_tokens", 0) or 0)
        tot_tok = int(getattr(usage, "total_tokens", in_tok + out_tok) or (in_tok + out_tok))
        self.last_usage = RerankUsage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            latency_ms=latency_ms,
            timed_out=timed_out,
            fallback_used=fallback_used,
        )
        self.total_input_tokens += in_tok
        self.total_output_tokens += out_tok
        self.call_count += 1
        if fallback_used:
            self.fallback_count += 1

    async def rerank(
        self,
        question: str,
        candidates: Sequence[RerankCandidate],
        *,
        top_k: int,
    ) -> list[int]:
        del top_k
        ordered = sorted(candidates, key=lambda item: (item.stage1_rank, item.index))
        if len(ordered) <= 1:
            return [cand.index for cand in ordered]

        head = ordered[: self._max_candidates]
        tail_indices = [cand.index for cand in ordered[self._max_candidates :]]
        payload = self._build_payload(question, head)
        started = time.perf_counter()

        request_kwargs: dict[str, Any] = {
            "model": self._model,
            "instructions": _LLM_RERANK_INSTRUCTIONS,
            "input": [{"role": "user", "content": payload}],
            "max_output_tokens": 200,
            "store": False,
            "temperature": 0,
            "text": _RERANK_TEXT_FORMAT,
        }
        try:
            response = await asyncio.wait_for(
                self._client.responses.create(**request_kwargs),
                timeout=self._timeout_seconds,
            )
            parsed = json.loads(getattr(response, "output_text", "") or "{}")
            has_relevant = parsed.get("has_relevant_evidence")
            if has_relevant is False:
                self._record_usage(
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    timed_out=False,
                    fallback_used=False,
                    response=response,
                )
                return []
            reranked = self._sanitize_order(parsed.get("ranked_indices"), head)
        except TimeoutError:
            self._record_usage(
                latency_ms=(time.perf_counter() - started) * 1000.0,
                timed_out=True,
                fallback_used=True,
            )
            return [cand.index for cand in ordered]
        except Exception:
            self._record_usage(
                latency_ms=(time.perf_counter() - started) * 1000.0,
                timed_out=False,
                fallback_used=True,
            )
            return [cand.index for cand in ordered]

        self._record_usage(
            latency_ms=(time.perf_counter() - started) * 1000.0,
            timed_out=False,
            fallback_used=False,
            response=response,
        )
        return reranked + tail_indices
