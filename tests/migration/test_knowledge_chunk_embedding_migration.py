"""KnowledgeChunk pgvector embedding migration (`927a1b2c3d4e`) in an isolated PostgreSQL schema."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core import config
from app.models.knowledge import KnowledgeChunk
from app.tests.db_extensions import EXTENSION_SCHEMA

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "apps/backend/alembic/versions/927a1b2c3d4e_add_knowledge_chunk_embedding_column.py"


def _module():
    spec = importlib.util.spec_from_file_location("knowledge_chunk_embedding_migration", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_single_forward_head() -> None:
    settings = Config(str(ROOT / "apps/backend/alembic.ini"))
    settings.set_main_option("script_location", str(ROOT / "apps/backend/alembic"))
    assert ScriptDirectory.from_config(settings).get_heads() == ["927a1b2c3d4e"]
    assert _module().down_revision == "926a1b2c3d4e"


async def _apply(connection, operation: str) -> None:
    def apply(sync) -> None:
        module = _module()
        module.op = Operations(MigrationContext.configure(sync))
        getattr(module, operation)()

    await connection.run_sync(apply)


@pytest_asyncio.fixture
async def schema_connection():
    assert config.DB_HOST in ("127.0.0.1", "localhost", "::1") and "test" in config.DB_NAME.lower()
    schema = "kc_emb_mig_" + uuid4().hex
    engine = create_async_engine(config.database_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}",public,{EXTENSION_SCHEMA}'))
            await connection.execute(text("CREATE TABLE knowledge_document (id CHAR(36) PRIMARY KEY)"))
            await connection.execute(
                text(
                    "CREATE TABLE knowledge_chunk ("
                    "id CHAR(36) PRIMARY KEY, "
                    "knowledge_document_id CHAR(36) NOT NULL REFERENCES knowledge_document(id), "
                    "chunk_index INTEGER NOT NULL, "
                    "chunk_text TEXT NOT NULL, "
                    "embedding_model VARCHAR(100), "
                    "vector_store_key VARCHAR(255) UNIQUE, "
                    "content_hash VARCHAR(64), "
                    "normalization_version VARCHAR(100), "
                    "knowledge_index_lock_marker INTEGER NOT NULL DEFAULT 0, "
                    "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
                    "CONSTRAINT uq_knowledge_chunk_order UNIQUE (knowledge_document_id, chunk_index), "
                    "CONSTRAINT chk_knowledge_chunk_index CHECK (chunk_index >= 0), "
                    "CONSTRAINT chk_knowledge_chunk_evidence_shape CHECK ("
                    "(content_hash IS NULL AND normalization_version IS NULL) OR "
                    "(content_hash ~ '^[0-9a-f]{64}$' AND length(trim(normalization_version)) > 0)), "
                    "CONSTRAINT chk_knowledge_chunk_knowledge_index_lock_marker CHECK (knowledge_index_lock_marker = 0)"
                    ")"
                )
            )
            yield connection
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


@pytest.mark.asyncio
async def test_knowledge_chunk_embedding_upgrade_and_downgrade(schema_connection) -> None:
    connection = schema_connection
    await _apply(connection, "upgrade")

    def inspect_upgraded(sync) -> None:
        inspector = inspect(sync)
        table = KnowledgeChunk.__table__
        actual = {item["name"]: item for item in inspector.get_columns(table.name)}
        assert set(actual) == set(table.columns.keys())
        assert actual["embedding"]["nullable"] is True
        assert {item["name"] for item in inspector.get_check_constraints(table.name)} == {
            constraint.name for constraint in table.constraints if constraint.__class__.__name__ == "CheckConstraint"
        }

    await connection.run_sync(inspect_upgraded)

    doc_id = str(uuid4())
    await connection.execute(text("INSERT INTO knowledge_document(id) VALUES (:id)"), {"id": doc_id})

    valid_vec = "[" + ",".join(["0.0"] * 1536) + "]"
    await connection.execute(
        text(
            "INSERT INTO knowledge_chunk (id, knowledge_document_id, chunk_index, chunk_text, embedding) "
            "VALUES (:id, :doc_id, 0, '유효 벡터 청크', CAST(:vec AS vector))"
        ),
        {"id": str(uuid4()), "doc_id": doc_id, "vec": valid_vec},
    )

    oversized_vec = "[" + ",".join(["0.0"] * 2001) + "]"
    with pytest.raises(IntegrityError):
        async with connection.begin_nested():
            await connection.execute(
                text(
                    "INSERT INTO knowledge_chunk (id, knowledge_document_id, chunk_index, chunk_text, embedding) "
                    "VALUES (:id, :doc_id, 1, '차원 초과', CAST(:vec AS vector))"
                ),
                {"id": str(uuid4()), "doc_id": doc_id, "vec": oversized_vec},
            )

    await _apply(connection, "downgrade")

    def inspect_downgraded(sync) -> None:
        inspector = inspect(sync)
        cols = {item["name"]: item for item in inspector.get_columns("knowledge_chunk")}
        assert "embedding" not in cols
        checks = {item["name"] for item in inspector.get_check_constraints("knowledge_chunk")}
        assert "chk_knowledge_chunk_embedding_dimension" not in checks

    await connection.run_sync(inspect_downgraded)
