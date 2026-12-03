"""Idempotent local loader for loading private MFDS evaluation corpus chunks into app DB.

Strictly limited to local PostgreSQL (`DB_HOST` in localhost/127.0.0.1/::1).
Zero imports from `ai_worker`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config
from app.core.chat_citation_retrieval import extract_section_code, format_contextual_chunk_text
from app.core.db.databases import AsyncSessionFactory, close_database
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentContractVersion,
    KnowledgeDocumentStatus,
)

DEFAULT_CORPUS_PATH = Path.home() / ".cache/dosey/mfds-corpus/corpus_chunks.jsonl"
LEGACY_CORPUS_PATH = Path("/tmp/dosey-mfds-eval-corpus/corpus_chunks.jsonl")
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-large"
DEFAULT_EMBEDDING_DIMENSIONS = 1536
_EMBED_BATCH_SIZE = 64
_EMBEDDING_PRICE_PER_1M_TOKENS = 0.13

_HTML_TAG_STRIP_RE = re.compile(
    r"</?(?:p|br|div|span|table|thead|tbody|tfoot|tr|td|th|col|colgroup|sup|sub|b|strong|i|em|u|ul|ol|li|font|h[1-6]|img|a|caption|section|article|paragraph|doc)\b[^>]*>",
    re.IGNORECASE,
)
_TRUNCATED_HTML_TAIL_RE = re.compile(r"<(?:td|tr|table|tbody|thead|span|div|p|font)\b[^>]*$", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


def _require_local_database() -> None:
    if config.DB_HOST not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError(f"Refusing to load local evaluation corpus into non-local DB_HOST={config.DB_HOST!r}")


def _clean_text(value: str) -> str:
    unescaped = html.unescape(value.replace("\r\n", "\n").replace("\r", "\n"))
    without_tags = _HTML_TAG_STRIP_RE.sub(" ", unescaped)
    without_tail = _TRUNCATED_HTML_TAIL_RE.sub("", without_tags)
    return _WHITESPACE_RE.sub(" ", without_tail).strip()


def _l2_normalize(vector: Sequence[float], *, expected_dim: int) -> list[float]:
    if len(vector) != expected_dim:
        raise ValueError(f"Expected embedding dimension {expected_dim}, got {len(vector)}")
    floats = [float(val) for val in vector]
    norm = math.sqrt(sum(val * val for val in floats))
    if norm == 0.0:
        return [0.0 for _ in floats]
    return [val / norm for val in floats]


def _extract_section_locator(raw: dict[str, Any], chunk_index: int) -> str:
    section = str(raw.get("section") or "DOC").strip()
    return f"{section}:p{chunk_index}"[:100]


async def _get_or_upsert_document(
    session: AsyncSession,
    *,
    docs_by_url: dict[str, KnowledgeDocument],
    source_url: str,
    source_version: str,
    item_name: str,
    source_code: str,
) -> tuple[KnowledgeDocument, bool]:
    cached = docs_by_url.get(source_url)
    if cached is not None:
        return cached, False

    doc = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.source_url == source_url,
                KnowledgeDocument.document_version == source_version,
            )
        )
    ).scalar_one_or_none()
    inserted = doc is None
    if doc is None:
        doc = KnowledgeDocument(
            title=item_name[:500],
            publisher=source_code[:255],
            source_url=source_url,
            document_version=source_version,
            record_contract_version=KnowledgeDocumentContractVersion.LEGACY_V1,
            document_status=KnowledgeDocumentStatus.ACTIVE,
        )
        session.add(doc)
        await session.flush()
    else:
        doc.title = item_name[:500]
        doc.publisher = source_code[:255]
        doc.document_status = KnowledgeDocumentStatus.ACTIVE
    docs_by_url[source_url] = doc
    return doc, inserted


async def _upsert_chunk(
    session: AsyncSession,
    *,
    doc: KnowledgeDocument,
    next_index_by_doc: dict[object, int],
    chunk_id: str,
    indexed_text: str,
    content_hash: str,
    norm_locator: str,
    embedding_model: str,
) -> bool:
    chunk = (
        await session.execute(select(KnowledgeChunk).where(KnowledgeChunk.vector_store_key == chunk_id))
    ).scalar_one_or_none()
    if chunk is not None:
        if chunk.content_hash != content_hash:
            chunk.embedding = None
        chunk.chunk_text = indexed_text
        chunk.embedding_model = embedding_model
        chunk.content_hash = content_hash
        chunk.normalization_version = norm_locator
        return False

    next_index = next_index_by_doc.get(doc.id)
    if next_index is None:
        existing_order = (
            await session.execute(
                select(KnowledgeChunk.chunk_index)
                .where(KnowledgeChunk.knowledge_document_id == doc.id)
                .order_by(KnowledgeChunk.chunk_index.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        next_index = 0 if existing_order is None else int(existing_order) + 1
    next_index_by_doc[doc.id] = next_index + 1
    session.add(
        KnowledgeChunk(
            knowledge_document_id=doc.id,
            chunk_index=next_index,
            chunk_text=indexed_text,
            embedding_model=embedding_model,
            vector_store_key=chunk_id[:255],
            content_hash=content_hash,
            normalization_version=norm_locator,
        )
    )
    return True


async def load_corpus_into_session(
    session: AsyncSession,
    *,
    corpus_path: Path,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
) -> tuple[int, int]:
    """Idempotently upsert active LEGACY_V1 documents and HTML-cleaned chunks from `corpus_chunks.jsonl`."""
    if not corpus_path.is_file():
        raise FileNotFoundError(f"Corpus JSONL file not found: {corpus_path}")

    raw_rows = [json.loads(line) for line in corpus_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not raw_rows:
        raise ValueError(f"Corpus JSONL file is empty: {corpus_path}")

    docs_by_url: dict[str, KnowledgeDocument] = {}
    next_index_by_doc: dict[object, int] = {}
    doc_upserts = 0
    chunk_upserts = 0

    for seq_idx, row in enumerate(raw_rows):
        chunk_id = str(row["chunk_id"]).strip()
        item_seq = str(row["item_seq"]).strip()
        item_name = str(row["item_name"]).strip()
        section = str(row["section"]).strip()
        source_code = str(row.get("source_code") or "MFDS_DATA_GO_KR_15095677_EVAL").strip()
        source_version = str(row.get("source_version") or "local-eval@1").strip()[:100]
        content = _clean_text(str(row["content"]))
        if not chunk_id or not item_seq or not item_name:
            raise ValueError(f"Invalid corpus row at index {seq_idx}")
        if not content:
            continue

        doc, doc_added = await _get_or_upsert_document(
            session,
            docs_by_url=docs_by_url,
            source_url=f"mfds://data.go.kr/15095677/{item_seq}"[:500],
            source_version=source_version,
            item_name=item_name,
            source_code=source_code,
        )
        doc_upserts += int(doc_added)

        indexed_text = f"{item_name} [{section}] {content}"
        chunk_added = await _upsert_chunk(
            session,
            doc=doc,
            next_index_by_doc=next_index_by_doc,
            chunk_id=chunk_id,
            indexed_text=indexed_text,
            content_hash=hashlib.sha256(indexed_text.encode("utf-8")).hexdigest(),
            norm_locator=_extract_section_locator(row, seq_idx),
            embedding_model=embedding_model,
        )
        chunk_upserts += int(chunk_added)

    await session.flush()
    return doc_upserts, chunk_upserts


async def embed_missing_chunks_in_session(
    session: AsyncSession,
    *,
    openai_client: AsyncOpenAI,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
    reembed: bool = False,
) -> tuple[int, int, float]:
    """Batch-embed active `LEGACY_V1` chunks with `[title | section]` contextual headers."""
    conditions = [
        KnowledgeDocument.document_status == KnowledgeDocumentStatus.ACTIVE,
        KnowledgeDocument.record_contract_version == KnowledgeDocumentContractVersion.LEGACY_V1,
        KnowledgeChunk.content_hash.is_not(None),
    ]
    if not reembed:
        conditions.append(KnowledgeChunk.embedding.is_(None))

    stmt = (
        select(KnowledgeChunk, KnowledgeDocument.title)
        .join(KnowledgeDocument, KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id)
        .where(*conditions)
        .order_by(KnowledgeChunk.knowledge_document_id, KnowledgeChunk.chunk_index)
    )
    pending: list[tuple[KnowledgeChunk, str]] = [(row[0], str(row[1])) for row in (await session.execute(stmt)).all()]
    if not pending:
        return 0, 0, 0.0

    embedded_count = 0
    total_tokens = 0
    for start in range(0, len(pending), _EMBED_BATCH_SIZE):
        batch = pending[start : start + _EMBED_BATCH_SIZE]
        batch_inputs = [
            format_contextual_chunk_text(
                title=doc_title,
                section_code=extract_section_code(chunk.normalization_version, chunk.vector_store_key),
                chunk_text=chunk.chunk_text,
            )
            for chunk, doc_title in batch
        ]
        response = await openai_client.embeddings.create(
            input=batch_inputs,
            model=embedding_model,
            dimensions=embedding_dimensions,
            encoding_format="float",
        )
        usage = getattr(response, "usage", None)
        if usage is not None and getattr(usage, "prompt_tokens", None):
            total_tokens += int(usage.prompt_tokens)
        for (chunk, _doc_title), emb_item in zip(batch, response.data, strict=True):
            chunk.embedding = _l2_normalize(emb_item.embedding, expected_dim=embedding_dimensions)
            chunk.embedding_model = embedding_model
            embedded_count += 1
        await session.flush()

    cost_usd = (total_tokens / 1_000_000.0) * _EMBEDDING_PRICE_PER_1M_TOKENS
    return embedded_count, total_tokens, cost_usd


async def _run(corpus_path: Path, *, embed: bool, reembed: bool = False) -> tuple[int, int, int, int, float]:
    _require_local_database()
    try:
        async with AsyncSessionFactory() as session:
            docs_added, chunks_added = await load_corpus_into_session(session, corpus_path=corpus_path)
            embedded_count = 0
            total_tokens = 0
            cost_usd = 0.0
            if embed:
                api_key = config.OPENAI_API_KEY.strip()
                if not api_key or api_key == "sk-not-configured":
                    raise RuntimeError("OPENAI_API_KEY must be configured when --embed is passed")
                client = AsyncOpenAI(api_key=api_key, max_retries=0)
                try:
                    embedded_count, total_tokens, cost_usd = await embed_missing_chunks_in_session(
                        session,
                        openai_client=client,
                        reembed=reembed,
                    )
                finally:
                    await client.close()
            await session.commit()
            return docs_added, chunks_added, embedded_count, total_tokens, cost_usd
    finally:
        await close_database()


def _resolve_default_corpus_path() -> Path:
    if DEFAULT_CORPUS_PATH.is_file():
        return DEFAULT_CORPUS_PATH
    if LEGACY_CORPUS_PATH.is_file():
        return LEGACY_CORPUS_PATH
    return DEFAULT_CORPUS_PATH


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load local MFDS eval corpus into local app DB knowledge tables.")
    parser.add_argument("--corpus-path", type=Path, default=_resolve_default_corpus_path())
    parser.add_argument(
        "--embed",
        action="store_true",
        help="Generate OpenAI embeddings and populate knowledge_chunk.embedding (pgvector) for NULL rows.",
    )
    parser.add_argument(
        "--reembed",
        action="store_true",
        help="Re-compute embeddings for all active chunks (requires --embed).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    docs_added, chunks_added, embedded_count, total_tokens, cost_usd = asyncio.run(
        _run(args.corpus_path, embed=args.embed, reembed=args.reembed)
    )
    print(
        f"Loaded local eval corpus: docs_added={docs_added}, chunks_added={chunks_added}, "
        f"embedded={embedded_count}, prompt_tokens={total_tokens}, cost_usd=${cost_usd:.6f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
