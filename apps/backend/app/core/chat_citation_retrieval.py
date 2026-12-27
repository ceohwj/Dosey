"""Local opt-in App-DB Chat evidence retriever for claim-citation validation.

Zero imports from `ai_worker` so Backend production code stays strictly within
`tests/contract/test_backend_ai_worker_import_boundary.py`.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from uuid import UUID

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.chat_citation_reranker import ChatEvidenceRerankerProtocol, RerankCandidate
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentContractVersion,
    KnowledgeDocumentStatus,
)

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-large"
DEFAULT_EMBEDDING_DIMENSIONS = 1536
CACHE_SCHEMA_VERSION = "chat-rag-embedding-cache@1"
_RRF_K = 60
_POOL_SIZE = 20

_WHITESPACE_RE = re.compile(r"\s+")
_WORD_TOKEN_RE = re.compile(r"[가-힣]{1,}|[0-9]+(?:\.[0-9]+)?|[a-zA-Z]+")
SECTION_LABELS: dict[str, str] = {
    "EE": "효능·효과",
    "UD": "용법·용량",
    "NB": "사용상의 주의사항",
}
_PAREN_CONTENT_RE = re.compile(r"\(([^)]+)\)")
_STRENGTH_SUFFIX_RE = re.compile(
    r"(?:\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)*(?:밀리그램|밀리그람|마이크로그램|그램|mg|mcg|ug|g|ml|mL|%|IU))+$",
    re.IGNORECASE,
)
_DOSAGE_FORM_SUFFIX_RE = re.compile(
    r"(?:서방정|장용정|구강붕해정|츄어블정|현탁정|발포정|필름코팅정|당의정|나정|"
    r"연질캡슐|경질캡슐|캡슐|시럽제|시럽|연고|크림|겔|패치|"
    r"내복액|내용액|외용액|경구액|구강액|점안액|점비액|현탁액|주사액|액제|"
    r"산제|과립|정)$"
)
_DRUG_MENTION_RE = re.compile(
    r"([가-힣a-zA-Z0-9]{2,}(?:서방정|장용정|구강붕해정|츄어블정|현탁정|발포정|필름코팅정|당의정|나정|"
    r"연질캡슐|경질캡슐|캡슐|시럽제|시럽|연고|크림|겔|패치|"
    r"내복액|내용액|외용액|경구액|구강액|점안액|점비액|현탁액|주사액|액제|"
    r"산제|과립|정)"
    r"(?:\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)*(?:밀리그램|밀리그람|마이크로그램|그램|mg|mcg|ug|g|ml|mL))?)"
    r"(?=$|[\s,.)?!~]|은|는|이|가|을|를|의|에|와|과|이랑|랑|도|만|부터|까지|처럼|보다)"
)
_NON_DRUG_EXACT: frozenset[str] = frozenset(
    {
        "결정",
        "과정",
        "가정",
        "감정",
        "개정",
        "걱정",
        "고정",
        "교정",
        "규정",
        "긍정",
        "기정",
        "단정",
        "다정",
        "방정",
        "배정",
        "보정",
        "부정",
        "사정",
        "산정",
        "설정",
        "수정",
        "시정",
        "신정",
        "안정",
        "애정",
        "열정",
        "예정",
        "우정",
        "인정",
        "일정",
        "재정",
        "적정",
        "정정",
        "제정",
        "조정",
        "증정",
        "지정",
        "진정",
        "추정",
        "측정",
        "특정",
        "판정",
        "표정",
        "한정",
        "행정",
        "불안정",
        "두정",
        "세정",
        "네정",
        "몇정",
        "어느정",
    }
)

QueryEmbedder = Callable[[str], Awaitable[tuple[float, ...]]]


class ChatCitationRetrievalError(RuntimeError):
    """Fail-closed retrieval error for `AppDbChatEvidenceRetriever`."""


class RevealedTextProtocol(Protocol):
    def reveal(self) -> str: ...


class ChatEvidenceItemProtocol(Protocol):
    @property
    def display_order(self) -> int: ...

    @property
    def knowledge_chunk_id(self) -> UUID: ...

    @property
    def source_code(self) -> str: ...

    @property
    def source_version(self) -> str: ...

    @property
    def locator(self) -> str: ...

    @property
    def content(self) -> RevealedTextProtocol: ...


class ChatEvidenceRetrieverProtocol(Protocol):
    async def retrieve(self, question: str) -> Sequence[ChatEvidenceItemProtocol]: ...


@dataclass(frozen=True, slots=True)
class RevealedEvidenceText:
    """Minimal `.reveal()` wrapper matching `ClosedDemoEvidence.content` without importing `ai_worker`."""

    _text: str = field(repr=False)

    def reveal(self) -> str:
        return self._text


@dataclass(frozen=True, slots=True)
class AppDbRetrievedEvidence:
    """Retrieved app-DB chunk carrying its persisted `knowledge_chunk_id`."""

    display_order: int
    knowledge_chunk_id: UUID
    source_code: str
    source_version: str
    locator: str
    content: RevealedEvidenceText
    content_sha256: str


@dataclass(frozen=True, slots=True)
class _LoadedChunk:
    knowledge_chunk_id: UUID
    source_code: str
    source_version: str
    locator: str
    chunk_text: str
    content_sha256: str
    tokens: tuple[str, ...]
    embedding: tuple[float, ...] | None
    has_db_embedding: bool = False
    document_title: str = ""
    section_code: str = ""
    aliases: tuple[str, ...] = ()


def _normalize_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def extract_section_code(normalization_version: str | None, vector_store_key: str | None) -> str:
    """Extract section code (`EE`, `UD`, `NB`, etc.) from chunk metadata."""
    if normalization_version:
        head = normalization_version.split(":", 1)[0].strip()
        if head:
            return head
    if vector_store_key:
        parts = vector_store_key.split(":")
        if len(parts) >= 3 and parts[2].strip():
            return parts[2].strip()
    return ""


def format_contextual_chunk_text(*, title: str, section_code: str, chunk_text: str) -> str:
    """Prepend `[title | section_label]` context header without mutating stored text."""
    clean_title = _normalize_text(title)
    clean_text = chunk_text.strip()
    if not clean_title:
        return clean_text
    if clean_text.startswith(f"[{clean_title}"):
        return clean_text
    label = SECTION_LABELS.get(section_code.upper(), section_code or "문서")
    return f"[{clean_title} | {label}] {clean_text}"


def extract_drug_aliases(title: str) -> tuple[str, ...]:
    """Derive searchable normalized aliases (full base, root without strength, ingredients)."""
    norm_title = _normalize_text(title)
    if not norm_title:
        return ()
    candidates: list[str] = []
    base = _PAREN_CONTENT_RE.sub("", norm_title).strip()
    for raw in (norm_title, base):
        compact = raw.replace(" ", "").lower()
        if len(compact) >= 3:
            candidates.append(compact)
        root = _STRENGTH_SUFFIX_RE.sub("", compact).strip()
        if len(root) >= 3:
            candidates.append(root)
            stem = _DOSAGE_FORM_SUFFIX_RE.sub("", root).strip()
            if len(stem) >= 3:
                candidates.append(stem)
    for group in _PAREN_CONTENT_RE.findall(norm_title):
        for piece in re.split(r"[,/·]+", group):
            compact = piece.strip().replace(" ", "").lower()
            if len(compact) >= 3:
                candidates.append(compact)
    return tuple(dict.fromkeys(candidates))


def extract_query_drug_mentions(question: str) -> tuple[str, ...]:
    """Extract explicit pharmaceutical product mentions (e.g. `노바스크정`, `이지엔6이브연질캡슐`)."""
    norm_q = _normalize_text(question)
    mentions: list[str] = []
    for match in _DRUG_MENTION_RE.finditer(norm_q):
        token = match.group(1)
        root = _STRENGTH_SUFFIX_RE.sub("", token)
        if root in _NON_DRUG_EXACT or token in _NON_DRUG_EXACT:
            continue
        stem = _DOSAGE_FORM_SUFFIX_RE.sub("", root)
        if len(stem) < 2 or stem.isdigit():
            continue
        mentions.append(token.lower())
    return tuple(dict.fromkeys(mentions))


def _match_query_drug_indices(question: str, chunks: Sequence[_LoadedChunk]) -> tuple[int, ...]:
    compact_q = _normalize_text(question).replace(" ", "").lower()
    if not compact_q:
        return ()
    return tuple(idx for idx, chunk in enumerate(chunks) if any(alias in compact_q for alias in chunk.aliases))


def tokenize_korean_lexical(text: str) -> tuple[str, ...]:
    normalized = _normalize_text(text).lower()
    if not normalized:
        return ()
    tokens: list[str] = []
    for word in _WORD_TOKEN_RE.findall(normalized):
        tokens.append(f"w:{word}")
        if len(word) >= 2:
            for idx in range(len(word) - 1):
                tokens.append(f"bg:{word[idx : idx + 2]}")
    return tuple(tokens)


def _l2_normalize(vector: Sequence[float], *, expected_dim: int) -> tuple[float, ...]:
    if len(vector) != expected_dim:
        raise ChatCitationRetrievalError(f"Expected embedding dimension {expected_dim}, got {len(vector)}")
    floats = [float(val) for val in vector]
    if any(not math.isfinite(val) for val in floats):
        raise ChatCitationRetrievalError("Embedding vector contains non-finite values")
    norm = math.sqrt(sum(val * val for val in floats))
    if norm == 0.0:
        return tuple(0.0 for _ in floats)
    return tuple(val / norm for val in floats)


def _embedding_cache_key(text: str, *, model: str, dimensions: int) -> str:
    return hashlib.sha256(f"{model}:{dimensions}:{text}".encode()).hexdigest()


def load_embedding_cache(
    cache_path: Path | None,
    *,
    model: str,
    dimensions: int,
) -> dict[str, tuple[float, ...]]:
    """Load precomputed local embedding cache if path is provided."""
    if cache_path is None:
        return {}
    if not cache_path.is_file():
        raise ChatCitationRetrievalError(f"Configured embedding cache file does not exist: {cache_path}")
    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ChatCitationRetrievalError("Embedding cache JSON root must be an object")
    if raw.get("schema_version") != CACHE_SCHEMA_VERSION:
        raise ChatCitationRetrievalError("Unsupported embedding cache schema_version")
    if raw.get("model") != model or raw.get("dimensions") != dimensions:
        raise ChatCitationRetrievalError("Embedding cache model/dimensions mismatch")
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        raise ChatCitationRetrievalError("Embedding cache entries must be an object")
    return {
        str(key): _l2_normalize(vec, expected_dim=dimensions)
        for key, vec in entries.items()
        if isinstance(vec, Sequence) and not isinstance(vec, (str, bytes))
    }


def _score_bm25(query_tokens: tuple[str, ...], chunks: Sequence[_LoadedChunk]) -> list[tuple[int, float]]:
    if not query_tokens or not chunks:
        return [(idx, 0.0) for idx in range(len(chunks))]
    k1 = 1.5
    b = 0.75
    n_docs = len(chunks)
    lengths = [len(chunk.tokens) for chunk in chunks]
    avg_len = sum(lengths) / n_docs if n_docs else 1.0
    doc_tfs = [Counter(chunk.tokens) for chunk in chunks]
    df: Counter[str] = Counter()
    for tf in doc_tfs:
        for token in tf:
            df[token] += 1

    unique_q = list(dict.fromkeys(query_tokens))
    scores: list[tuple[int, float]] = []
    for idx, tf in enumerate(doc_tfs):
        doc_len = lengths[idx] or 1
        total = 0.0
        for token in unique_q:
            freq = tf.get(token, 0)
            if freq == 0:
                continue
            token_df = df.get(token, 0)
            idf = math.log(1.0 + (n_docs - token_df + 0.5) / (token_df + 0.5))
            denom = freq + k1 * (1.0 - b + b * (doc_len / avg_len))
            total += idf * ((freq * (k1 + 1.0)) / denom)
        scores.append((idx, total))
    scores.sort(key=lambda item: (-item[1], chunks[item[0]].knowledge_chunk_id.hex))
    return scores


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


class AppDbChatEvidenceRetriever:
    """Retrieves active MFDS/evaluation `knowledge_chunk` rows from app DB.

    When an OpenAI client/query_embedder and precomputed dense vectors are available,
    combines BM25 lexical + dense cosine similarity via deterministic RRF (`k=60`)
    and applies `min_dense_score` filtering for negative-query abstention.
    """

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        openai_client: AsyncOpenAI | None = None,
        embedding_cache_path: Path | None = None,
        embedding_model: str = DEFAULT_EMBEDDING_MODEL,
        embedding_dimension: int = DEFAULT_EMBEDDING_DIMENSIONS,
        top_k: int = 5,
        min_dense_score: float = 0.50,
        query_embedder: QueryEmbedder | None = None,
        reranker: ChatEvidenceRerankerProtocol | None = None,
        rerank_pool_size: int = 15,
    ) -> None:
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        if rerank_pool_size <= 0:
            raise ValueError("rerank_pool_size must be positive")
        if not 0.0 <= min_dense_score <= 1.0:
            raise ValueError("min_dense_score must be in [0, 1]")
        self._session_factory = session_factory
        self._openai_client = openai_client
        self._embedding_model = embedding_model
        self._embedding_dimension = embedding_dimension
        self._top_k = top_k
        self._min_dense_score = min_dense_score
        self._query_embedder = query_embedder
        self._reranker = reranker
        self._rerank_pool_size = rerank_pool_size
        self._cached_vectors = load_embedding_cache(
            embedding_cache_path,
            model=embedding_model,
            dimensions=embedding_dimension,
        )

    async def _embed_query(self, question: str) -> tuple[float, ...] | None:
        cached = self._cached_vectors.get(
            _embedding_cache_key(question, model=self._embedding_model, dimensions=self._embedding_dimension)
        )
        if cached is not None:
            return cached
        if self._query_embedder is not None:
            raw = await self._query_embedder(question)
            return _l2_normalize(raw, expected_dim=self._embedding_dimension)
        if self._openai_client is None:
            return None
        try:
            response = await self._openai_client.embeddings.create(
                input=[question],
                model=self._embedding_model,
                dimensions=self._embedding_dimension,
                encoding_format="float",
            )
            vector = response.data[0].embedding
        except Exception as exc:
            raise ChatCitationRetrievalError(f"Failed to embed chat query: {type(exc).__name__}") from exc
        return _l2_normalize(vector, expected_dim=self._embedding_dimension)

    async def _load_active_chunks(self) -> list[_LoadedChunk]:
        stmt = (
            select(
                KnowledgeChunk.id,
                KnowledgeChunk.chunk_index,
                KnowledgeChunk.chunk_text,
                KnowledgeChunk.normalization_version,
                KnowledgeChunk.vector_store_key,
                KnowledgeChunk.embedding.is_not(None).label("has_db_embedding"),
                KnowledgeDocument.title,
                KnowledgeDocument.publisher,
                KnowledgeDocument.document_version,
            )
            .join(KnowledgeDocument, KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id)
            .where(
                KnowledgeDocument.document_status == KnowledgeDocumentStatus.ACTIVE,
                KnowledgeDocument.record_contract_version == KnowledgeDocumentContractVersion.LEGACY_V1,
                KnowledgeChunk.content_hash.is_not(None),
            )
            .order_by(KnowledgeDocument.id, KnowledgeChunk.chunk_index)
        )
        async with self._session_factory() as session:
            rows = (await session.execute(stmt)).all()

        chunks: list[_LoadedChunk] = []
        for row in rows:
            source_code = (row.publisher or "LOCAL_EVAL_MFDS").strip()
            source_version = (row.document_version or "local-eval@1").strip()
            section_loc = (row.normalization_version or row.vector_store_key or f"chunk:{row.chunk_index}").strip()
            section_code = extract_section_code(row.normalization_version, row.vector_store_key)
            contextual_text = format_contextual_chunk_text(
                title=row.title,
                section_code=section_code,
                chunk_text=row.chunk_text,
            )
            locator = f"{row.title} ({section_loc})"[:500]
            cache_key = _embedding_cache_key(
                row.chunk_text,
                model=self._embedding_model,
                dimensions=self._embedding_dimension,
            )
            chunks.append(
                _LoadedChunk(
                    knowledge_chunk_id=row.id,
                    source_code=source_code[:100],
                    source_version=source_version[:200],
                    locator=locator,
                    chunk_text=row.chunk_text,
                    content_sha256=hashlib.sha256(row.chunk_text.encode("utf-8")).hexdigest(),
                    tokens=tokenize_korean_lexical(contextual_text),
                    embedding=self._cached_vectors.get(cache_key),
                    has_db_embedding=bool(row.has_db_embedding),
                    document_title=row.title,
                    section_code=section_code,
                    aliases=extract_drug_aliases(row.title),
                )
            )
        return chunks

    async def _query_pgvector_dense_scores(
        self,
        *,
        query_vec: tuple[float, ...],
        idx_by_chunk_id: dict[UUID, int],
        bm25_candidate_indices: Sequence[int],
        chunks: Sequence[_LoadedChunk],
        allowed_chunk_ids: Sequence[UUID] | None = None,
    ) -> list[tuple[int, float]]:
        query_list = list(query_vec)
        distance_expr = KnowledgeChunk.embedding.cosine_distance(query_list)
        base_filters = [
            KnowledgeDocument.document_status == KnowledgeDocumentStatus.ACTIVE,
            KnowledgeDocument.record_contract_version == KnowledgeDocumentContractVersion.LEGACY_V1,
            KnowledgeChunk.content_hash.is_not(None),
            KnowledgeChunk.embedding.is_not(None),
        ]
        scores_by_idx: dict[int, float] = {}
        async with self._session_factory() as session:
            if allowed_chunk_ids:
                scoped_stmt = (
                    select(KnowledgeChunk.id, distance_expr.label("distance"))
                    .join(KnowledgeDocument, KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id)
                    .where(*base_filters, KnowledgeChunk.id.in_(allowed_chunk_ids))
                    .order_by(distance_expr, KnowledgeChunk.id)
                    .limit(_POOL_SIZE)
                )
                for chunk_id, distance in (await session.execute(scoped_stmt)).all():
                    idx = idx_by_chunk_id.get(chunk_id)
                    if idx is not None and distance is not None:
                        scores_by_idx[idx] = 1.0 - float(distance)

            if not allowed_chunk_ids or len(allowed_chunk_ids) < self._top_k:
                top_stmt = (
                    select(KnowledgeChunk.id, distance_expr.label("distance"))
                    .join(KnowledgeDocument, KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id)
                    .where(*base_filters)
                    .order_by(distance_expr, KnowledgeChunk.id)
                    .limit(_POOL_SIZE)
                )
                for chunk_id, distance in (await session.execute(top_stmt)).all():
                    idx = idx_by_chunk_id.get(chunk_id)
                    if idx is not None and distance is not None and idx not in scores_by_idx:
                        scores_by_idx[idx] = 1.0 - float(distance)

            missing_bm25_ids = [
                chunks[idx].knowledge_chunk_id
                for idx in bm25_candidate_indices
                if idx not in scores_by_idx and chunks[idx].has_db_embedding
            ]
            if missing_bm25_ids:
                missing_stmt = select(KnowledgeChunk.id, distance_expr.label("distance")).where(
                    KnowledgeChunk.id.in_(missing_bm25_ids),
                    KnowledgeChunk.embedding.is_not(None),
                )
                for chunk_id, distance in (await session.execute(missing_stmt)).all():
                    idx = idx_by_chunk_id.get(chunk_id)
                    if idx is not None and distance is not None:
                        scores_by_idx[idx] = 1.0 - float(distance)

        dense_scores = list(scores_by_idx.items())
        dense_scores.sort(key=lambda item: (-item[1], chunks[item[0]].knowledge_chunk_id.hex))
        return dense_scores

    @staticmethod
    def _build_scoped_ranks(
        ranked: Sequence[tuple[int, float]],
        *,
        matched_set: set[int],
        top_k: int,
        positive_only: bool = False,
    ) -> dict[int, int]:
        if not matched_set:
            items = [(idx, s) for idx, s in ranked[:_POOL_SIZE] if not positive_only or s > 0]
            return {idx: rank for rank, (idx, _) in enumerate(items, start=1)}
        scoped = [(idx, s) for idx, s in ranked if idx in matched_set and (not positive_only or s > 0)][:_POOL_SIZE]
        if len(matched_set) < top_k:
            extra = [(idx, s) for idx, s in ranked if idx not in matched_set and (not positive_only or s > 0)][
                : max(0, _POOL_SIZE - len(scoped))
            ]
            scoped.extend(extra)
        return {idx: rank for rank, (idx, _) in enumerate(scoped, start=1)}

    def _select_hybrid_indices(
        self,
        *,
        chunks: Sequence[_LoadedChunk],
        bm25_ranks: dict[int, int],
        dense_scores: Sequence[tuple[int, float]],
        matched_set: set[int],
        limit: int | None = None,
    ) -> list[int]:
        dense_score_by_idx = dict(dense_scores)
        dense_ranks = self._build_scoped_ranks(dense_scores, matched_set=matched_set, top_k=self._top_k)

        rrf_scores: list[tuple[int, float]] = []
        for idx in set(bm25_ranks) | set(dense_ranks):
            dense_score = dense_score_by_idx.get(idx, -1.0)
            if matched_set and idx in matched_set:
                if idx not in bm25_ranks and dense_score < self._min_dense_score * 0.5:
                    continue
            elif (dense_score < self._min_dense_score and idx not in bm25_ranks) or (
                dense_score < self._min_dense_score * 0.75
            ):
                continue
            score = (1.0 / (_RRF_K + bm25_ranks[idx]) if idx in bm25_ranks else 0.0) + (
                1.0 / (_RRF_K + dense_ranks[idx]) if idx in dense_ranks else 0.0
            )
            rrf_scores.append((idx, score))
        rrf_scores.sort(
            key=lambda item: (
                -(1 if item[0] in matched_set else 0),
                -item[1],
                chunks[item[0]].knowledge_chunk_id.hex,
            )
        )
        effective_limit = self._top_k if limit is None else limit
        selected = [idx for idx, _ in rrf_scores[:effective_limit]]
        if not selected:
            raise ChatCitationRetrievalError("No evidence chunk met retrieval relevance threshold")
        return selected

    def _select_bm25_indices(
        self,
        bm25_ranked: Sequence[tuple[int, float]],
        *,
        matched_set: set[int],
        limit: int | None = None,
    ) -> list[int]:
        positive = [idx for idx, score in bm25_ranked if score > 0.0]
        if matched_set:
            scoped = [idx for idx in positive if idx in matched_set]
            if len(scoped) < self._top_k:
                scoped.extend(idx for idx in positive if idx not in matched_set)
            positive = scoped
        if not positive:
            raise ChatCitationRetrievalError("No lexical evidence match found for chat query")
        effective_limit = self._top_k if limit is None else limit
        return positive[:effective_limit]

    async def _rerank_candidates(
        self,
        *,
        question: str,
        chunks: Sequence[_LoadedChunk],
        candidate_indices: Sequence[int],
    ) -> list[int]:
        if self._reranker is None or len(candidate_indices) <= 1:
            return list(candidate_indices)[: self._top_k]
        candidates = [
            RerankCandidate(
                index=idx,
                title=chunks[idx].document_title,
                section_code=chunks[idx].section_code,
                chunk_text=chunks[idx].chunk_text,
                stage1_rank=rank,
                aliases=chunks[idx].aliases,
            )
            for rank, idx in enumerate(candidate_indices, start=1)
        ]
        reranked = await self._reranker.rerank(question, candidates, top_k=self._top_k)
        if not reranked:
            raise ChatCitationRetrievalError("Reranker found no relevant evidence for chat query")
        allowed = set(candidate_indices)
        ordered = [idx for idx in dict.fromkeys(reranked) if idx in allowed]
        for idx in candidate_indices:
            if idx not in ordered:
                ordered.append(idx)
        return ordered[: self._top_k]

    async def retrieve(self, question: str) -> tuple[AppDbRetrievedEvidence, ...]:
        normalized_question = _normalize_text(question)
        if not normalized_question:
            raise ChatCitationRetrievalError("Question must not be blank for retrieval")

        chunks = await self._load_active_chunks()
        if not chunks:
            raise ChatCitationRetrievalError("No active indexed knowledge chunks available in app DB")

        matched_indices = _match_query_drug_indices(normalized_question, chunks)
        matched_set = set(matched_indices)
        if not matched_set and extract_query_drug_mentions(normalized_question):
            raise ChatCitationRetrievalError("Requested medication is not present in indexed knowledge corpus")

        bm25_ranked = _score_bm25(tokenize_korean_lexical(normalized_question), chunks)
        has_db_vectors = any(chunk.has_db_embedding for chunk in chunks)
        has_cache_vectors = any(chunk.embedding is not None for chunk in chunks)
        query_vec = await self._embed_query(normalized_question) if (has_db_vectors or has_cache_vectors) else None
        candidate_limit = max(self._top_k, self._rerank_pool_size) if self._reranker is not None else self._top_k

        if query_vec is None or not (has_db_vectors or has_cache_vectors):
            candidate_indices = self._select_bm25_indices(bm25_ranked, matched_set=matched_set, limit=candidate_limit)
        else:
            bm25_ranks = self._build_scoped_ranks(
                bm25_ranked, matched_set=matched_set, top_k=self._top_k, positive_only=True
            )
            if has_db_vectors:
                idx_by_chunk_id = {chunk.knowledge_chunk_id: idx for idx, chunk in enumerate(chunks)}
                allowed_ids = [chunks[idx].knowledge_chunk_id for idx in matched_indices] if matched_set else None
                dense_scores = await self._query_pgvector_dense_scores(
                    query_vec=query_vec,
                    idx_by_chunk_id=idx_by_chunk_id,
                    bm25_candidate_indices=list(bm25_ranks),
                    chunks=chunks,
                    allowed_chunk_ids=allowed_ids,
                )
            else:
                dense_scores = [
                    (idx, _cosine(query_vec, chunk.embedding) if chunk.embedding is not None else -1.0)
                    for idx, chunk in enumerate(chunks)
                ]
                dense_scores.sort(key=lambda item: (-item[1], chunks[item[0]].knowledge_chunk_id.hex))
            candidate_indices = self._select_hybrid_indices(
                chunks=chunks,
                bm25_ranks=bm25_ranks,
                dense_scores=dense_scores,
                matched_set=matched_set,
                limit=candidate_limit,
            )

        selected_indices = await self._rerank_candidates(
            question=normalized_question,
            chunks=chunks,
            candidate_indices=candidate_indices,
        )

        return tuple(
            AppDbRetrievedEvidence(
                display_order=order,
                knowledge_chunk_id=chunks[idx].knowledge_chunk_id,
                source_code=chunks[idx].source_code,
                source_version=chunks[idx].source_version,
                locator=chunks[idx].locator,
                content=RevealedEvidenceText(chunks[idx].chunk_text),
                content_sha256=chunks[idx].content_sha256,
            )
            for order, idx in enumerate(selected_indices, start=1)
        )
