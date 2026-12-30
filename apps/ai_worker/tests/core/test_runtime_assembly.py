"""Consumer runtime 조립과 실패 격리 경계를 검증합니다(#233)."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import URL
from sqlalchemy.pool import NullPool

from ai_worker.core import runtime_assembly
from ai_worker.core.config import Config
from ai_worker.core.consumer_execution import LeaseAwareConsumerExecution
from ai_worker.core.errors import WorkerError
from ai_worker.core.job_execution import (
    LeaseNotAcquired,
    LeaseRejectionReason,
)
from ai_worker.core.outbox_publisher import OutboxPublisher
from ai_worker.core.provider_observability import (
    create_worker_provider_call_context_from_trace_id,
)
from ai_worker.core.quarantine import (
    QuarantineExecution,
    QuarantineFailureCode,
    QuarantineRequest,
    RejectedWorkerDelivery,
)
from ai_worker.core.results import HandlerSuccess
from ai_worker.core.runtime_assembly import (
    RoutingResultStore,
    SessionScopedDeliveryExecution,
    SessionScopedRejectedDeliveryExecution,
    build_worker_runtime,
    create_clova_ocr_engine,
    create_protected_control_engine,
    create_protected_data_engine,
    create_session_factory,
    create_worker_engine,
)
from ai_worker.core.stream import WorkerDelivery
from ai_worker.schemas.messages import JobType, WorkerMessage
from ocr_runtime.clova_engine import ClovaOcrEngine
from ocr_runtime.openai_vision_engine import OpenAiVisionOcrEngine
from provider_contracts.observability import DeploymentEnvironment
from provider_contracts.ocr import OcrEngine

_BASE_SETTINGS: dict[str, Any] = {
    "ENV": DeploymentEnvironment.LOCAL,
    "DB_HOST": "127.0.0.1",
    "DB_NAME": "test",
    "DB_USER": "worker",
    "DB_PASSWORD": "worker-password",
    "OCR_PROVIDER": "clova",
    "CLOVA_OCR_INVOKE_URL": "https://clova.test/ocr",
    "CLOVA_OCR_SECRET": "synthetic-clova-secret",
    "STORAGE_DIR": "/tmp/medical-documents",
}


def _config(**overrides: Any) -> Config:
    return Config(_env_file=None, **{**_BASE_SETTINGS, **overrides})  # type: ignore[call-arg]


def _delivery() -> WorkerDelivery:
    # runtime이 delivery의 job_type으로 종류별 실행 상한을 고르므로 실제 message를 사용합니다.
    from ai_worker.tests.core.test_consumer_execution import build_message

    return WorkerDelivery(stream_message_id="1-0", message=build_message())


class _StubSession:
    async def __aenter__(self) -> "_StubSession":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _RaisingExecution:
    def __init__(self, error: BaseException) -> None:
        self._error = error
        self.calls = 0

    async def execute(self, delivery: WorkerDelivery) -> object:
        self.calls += 1
        raise self._error


class _RecordingQuarantineExecution:
    def __init__(self) -> None:
        self.requests: list[QuarantineRequest] = []

    async def execute(self, request: QuarantineRequest) -> object:
        self.requests.append(request)
        return request


class _RejectedLeaseExecution:
    async def execute(self, delivery: WorkerDelivery) -> object:
        _ = delivery
        return LeaseNotAcquired(
            rejection_reason=LeaseRejectionReason.EVENT_MISMATCH,
        )


# --- 설정 검증 -------------------------------------------------------------


def test_config_requires_database_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for setting_name in (
        "DB_HOST",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
    ):
        monkeypatch.delenv(setting_name, raising=False)

    with pytest.raises(ValidationError):
        Config(
            _env_file=None,
            ENV=DeploymentEnvironment.LOCAL,
        )  # type: ignore[call-arg]


def test_config_builds_database_url_with_special_characters() -> None:
    config = _config(DB_PASSWORD="p@ss/w%rd")

    rendered = config.database_url.render_as_string(hide_password=False)

    assert rendered.startswith("postgresql+asyncpg://worker:")
    assert "p%40ss%2Fw%25rd" in rendered


def test_worker_engine_hides_database_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    engine = MagicMock()

    def fake_create_async_engine(url, **options):
        captured["url"] = url
        captured.update(options)
        return engine

    monkeypatch.setattr(runtime_assembly, "create_async_engine", fake_create_async_engine)
    assert create_worker_engine(_config()) is engine
    assert captured["hide_parameters"] is True


def test_protected_engine_factory_refuses_disabled_configuration() -> None:
    with pytest.raises(RuntimeError, match="PROTECTED_RETRIEVAL_DISABLED"):
        create_protected_data_engine(_config())
    with pytest.raises(RuntimeError, match="PROTECTED_RETRIEVAL_DISABLED"):
        create_protected_control_engine(_config())


@pytest.mark.parametrize(
    ("factory", "expected_user", "application_name"),
    [
        (create_protected_data_engine, "protected_actor", "protected-retrieval-data"),
        (create_protected_control_engine, "protected_controller", "protected-retrieval-control"),
    ],
)
def test_protected_engines_use_distinct_short_lived_non_logging_connections(
    monkeypatch: pytest.MonkeyPatch,
    factory,
    expected_user: str,
    application_name: str,
) -> None:
    captured: dict[str, object] = {}
    expected_engine = object()

    def fake_create_async_engine(url, **options):
        captured["url"] = url
        captured.update(options)
        return expected_engine

    monkeypatch.setattr(runtime_assembly, "create_async_engine", fake_create_async_engine)
    config = _config(
        PROTECTED_RETRIEVAL_ENABLED=True,
        PROTECTED_DB_HOST="protected.test",
        PROTECTED_DB_NAME="protected_test",
        PROTECTED_DB_USER="protected_actor",
        PROTECTED_DB_PASSWORD="synthetic-password",
        PROTECTED_DB_CONTROL_USER="protected_controller",
        PROTECTED_DB_CONTROL_PASSWORD="synthetic-control-password",
        PROTECTED_DB_SCHEMA="synthetic_protected",
        PROTECTED_DB_ACCESS_ROLE="synthetic_protected_access",
        PROTECTED_DB_CONTROL_ROLE="synthetic_protected_control",
        PROTECTED_APPROVAL_REPOSITORY="AI-HealthCare-05/AH_05_04",
        PROTECTED_APPROVAL_BRANCH="develop",
        PROTECTED_APPROVAL_GITHUB_TOKEN="synthetic-github-token",
    )

    engine = factory(config)

    assert engine is expected_engine
    assert cast(URL, captured["url"]).username == expected_user
    assert captured["url"] != config.database_url
    assert captured["echo"] is False
    assert captured["pool_pre_ping"] is True
    assert captured["poolclass"] is NullPool
    assert captured["connect_args"] == {
        "timeout": config.DB_CONNECT_TIMEOUT,
        "server_settings": {"application_name": application_name},
    }


@pytest.mark.asyncio
async def test_control_service_factory_uses_only_control_engine_and_validates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = object()
    source = object()
    captured: dict[str, object] = {}

    class FakeService:
        def __init__(self, supplied_engine, **options) -> None:
            captured["engine"] = supplied_engine
            captured.update(options)
            self.validated = False

        async def validate(self) -> None:
            self.validated = True
            captured["validated"] = True

        async def close(self) -> None:
            captured["closed"] = True

    monkeypatch.setattr(runtime_assembly, "create_protected_control_engine", lambda config: engine)
    monkeypatch.setattr(runtime_assembly, "PostgresqlProtectedAuthorizationControlService", FakeService)
    config = _config(
        PROTECTED_RETRIEVAL_ENABLED=True,
        PROTECTED_DB_HOST="protected.test",
        PROTECTED_DB_NAME="protected_test",
        PROTECTED_DB_USER="protected_actor",
        PROTECTED_DB_PASSWORD="synthetic-password",
        PROTECTED_DB_CONTROL_USER="protected_controller",
        PROTECTED_DB_CONTROL_PASSWORD="synthetic-control-password",
        PROTECTED_DB_SCHEMA="synthetic_protected",
        PROTECTED_DB_ACCESS_ROLE="synthetic_protected_access",
        PROTECTED_DB_CONTROL_ROLE="synthetic_protected_control",
        PROTECTED_APPROVAL_REPOSITORY="AI-HealthCare-05/AH_05_04",
        PROTECTED_APPROVAL_BRANCH="develop",
        PROTECTED_APPROVAL_GITHUB_TOKEN="synthetic-github-token",
    )

    service = cast(
        FakeService,
        await runtime_assembly.create_protected_authorization_control_service(config, source),  # type: ignore[arg-type]
    )

    assert service.validated is True
    assert captured == {
        "engine": engine,
        "schema": "synthetic_protected",
        "data_access_role": "synthetic_protected_access",
        "control_role": "synthetic_protected_control",
        "approval_source": source,
        "validated": True,
    }


@pytest.mark.asyncio
async def test_control_service_factory_closes_on_validation_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = False

    class FailingService:
        def __init__(self, *_: object, **__: object) -> None:
            pass

        async def validate(self) -> None:
            raise RuntimeError("synthetic validation failure")

        async def close(self) -> None:
            nonlocal closed
            closed = True

    monkeypatch.setattr(runtime_assembly, "create_protected_control_engine", lambda config: object())
    monkeypatch.setattr(runtime_assembly, "PostgresqlProtectedAuthorizationControlService", FailingService)
    config = _config(
        PROTECTED_RETRIEVAL_ENABLED=True,
        PROTECTED_DB_HOST="protected.test",
        PROTECTED_DB_NAME="protected_test",
        PROTECTED_DB_USER="protected_actor",
        PROTECTED_DB_PASSWORD="synthetic-password",
        PROTECTED_DB_CONTROL_USER="protected_controller",
        PROTECTED_DB_CONTROL_PASSWORD="synthetic-control-password",
        PROTECTED_DB_SCHEMA="synthetic_protected",
        PROTECTED_DB_ACCESS_ROLE="synthetic_protected_access",
        PROTECTED_DB_CONTROL_ROLE="synthetic_protected_control",
        PROTECTED_APPROVAL_REPOSITORY="AI-HealthCare-05/AH_05_04",
        PROTECTED_APPROVAL_BRANCH="develop",
        PROTECTED_APPROVAL_GITHUB_TOKEN="synthetic-github-token",
    )

    with pytest.raises(RuntimeError, match="synthetic validation failure"):
        await runtime_assembly.create_protected_authorization_control_service(config, object())  # type: ignore[arg-type]

    assert closed is True


@pytest.mark.asyncio
async def test_control_service_factory_rejects_incomplete_config_before_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine_calls = 0

    def unexpected_engine(config: Config) -> object:
        nonlocal engine_calls
        engine_calls += 1
        return object()

    monkeypatch.setattr(runtime_assembly, "create_protected_control_engine", unexpected_engine)

    with pytest.raises(RuntimeError, match="PROTECTED_RETRIEVAL_CONFIG_INVALID"):
        await runtime_assembly.create_protected_authorization_control_service(_config(), object())  # type: ignore[arg-type]

    assert engine_calls == 0


def test_config_rejects_heartbeat_interval_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError):
        _config(
            WORKER_LEASE_DURATION_SECONDS=30.0,
            WORKER_HEARTBEAT_INTERVAL_SECONDS=30.0,
        )


def test_config_rejects_hard_timeout_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError):
        _config(
            WORKER_LEASE_DURATION_SECONDS=30.0,
            WORKER_HEARTBEAT_INTERVAL_SECONDS=5.0,
            WORKER_HARD_TIMEOUT_SECONDS=30.0,
        )


def test_config_has_approved_worker_runtime_defaults() -> None:
    config = _config()

    assert config.WORKER_HARD_TIMEOUT_SECONDS == 60.0
    assert config.WORKER_LEASE_DURATION_SECONDS == 75.0
    assert config.WORKER_HEARTBEAT_INTERVAL_SECONDS == 10.0
    assert config.lease_duration.total_seconds() == 75.0
    assert config.heartbeat_interval.total_seconds() == 10.0


def test_config_rejects_hard_timeout_plus_completion_budget_exceeding_lease() -> None:
    with pytest.raises(
        ValidationError,
        match="WORKER_HARD_TIMEOUT_SECONDS와 OCR_RESPONSE_MARGIN_SECONDS",
    ):
        _config(
            WORKER_LEASE_DURATION_SECONDS=64.0,
            WORKER_HARD_TIMEOUT_SECONDS=60.0,
            OCR_RESPONSE_MARGIN_SECONDS=5.0,
        )


def test_config_rejects_ocr_deadline_exceeding_worker_hard_timeout() -> None:
    with pytest.raises(
        ValidationError,
        match="OCR_REQUEST_DEADLINE_SECONDS",
    ):
        _config(
            OCR_REQUEST_DEADLINE_SECONDS=61.0,
            WORKER_HARD_TIMEOUT_SECONDS=60.0,
        )


def test_create_clova_ocr_engine_builds_real_shared_engine(
    tmp_path,
) -> None:
    config = _config(STORAGE_DIR=str(tmp_path))

    ocr_engine = create_clova_ocr_engine(
        config,
        trace_id="a" * 32,
    )

    assert isinstance(ocr_engine, ClovaOcrEngine)
    assert "synthetic-clova-secret" not in repr(ocr_engine)


def test_create_configured_ocr_engine_requires_consent_for_openai_vision(tmp_path) -> None:
    from ai_worker.core.runtime_assembly import create_configured_ocr_engine

    class _Gate:
        async def check(self) -> None:
            return None

    config = Config(  # type: ignore[call-arg]
        _env_file=None,
        ENV=DeploymentEnvironment.LOCAL,
        DB_HOST="127.0.0.1",
        DB_NAME="test",
        DB_USER="worker",
        DB_PASSWORD="worker-password",
        OCR_PROVIDER="openai_vision",
        OPENAI_API_KEY=SecretStr("synthetic-openai-key"),
        STORAGE_DIR=str(tmp_path),
    )

    with pytest.raises(RuntimeError, match="OcrConsentGate"):
        create_configured_ocr_engine(config, trace_id="b" * 32, consent_gate=None)

    gate = _Gate()
    ocr_engine = create_configured_ocr_engine(config, trace_id="b" * 32, consent_gate=gate)  # type: ignore[arg-type]

    assert isinstance(ocr_engine, OpenAiVisionOcrEngine)
    assert ocr_engine._consent_check == gate.check
    assert "synthetic-openai-key" not in repr(ocr_engine)


# --- Handler 등록 경계 -----------------------------------------------------


def test_ocr_handler_is_not_registered_without_a_provider() -> None:
    execution = SessionScopedDeliveryExecution(
        config=_config(),
        session_factory=create_session_factory(_engine_stub()),
        acknowledger=_AcknowledgerStub(),
        clock=lambda: datetime.now(UTC),
        logger=logging.getLogger("test"),
        ocr_provider=None,
    )

    assert execution.registered_types == frozenset()


def test_routing_result_store_rejects_unknown_handler_type() -> None:
    store = RoutingResultStore({})
    result = HandlerSuccess(
        event_id=uuid4(),
        job_id=uuid4(),
        handler_type=JobType.OCR,
    )

    with pytest.raises(WorkerError) as exc_info:
        asyncio.run(store.save(message=None, result=result))  # type: ignore[arg-type]

    assert exc_info.value.failure_code == "INTERNAL_ERROR"


# --- 실패 격리 -------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        WorkerError(failure_code="DEPENDENCY_UNAVAILABLE"),
        RuntimeError("provider raw response should never be logged"),
    ],
)
async def test_delivery_failure_does_not_escape_execution_boundary(
    error: BaseException,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """한 메시지 실패가 Consumer process를 종료시키지 않아야 합니다."""

    execution = SessionScopedDeliveryExecution(
        config=_config(),
        session_factory=lambda: _StubSession(),  # type: ignore[arg-type, return-value]
        acknowledger=_AcknowledgerStub(),
        clock=lambda: datetime.now(UTC),
        logger=logging.getLogger("ai_worker.test"),
        ocr_provider=None,
    )
    inner = _RaisingExecution(error)
    # 실행 경계만 검증하므로 lease·DB 조립 없이 실패하는 실행으로 바꿉니다.
    execution._build_execution = lambda session, *, job_type: cast(  # type: ignore[method-assign]
        LeaseAwareConsumerExecution, inner
    )

    with caplog.at_level(logging.WARNING, logger="ai_worker.test"):
        assert await execution.execute(_delivery()) is None

    assert inner.calls == 1
    assert "provider raw response should never be logged" not in caplog.text


@pytest.mark.asyncio
async def test_rejected_delivery_is_converted_to_quarantine_request() -> None:
    received_at = datetime.now(UTC)
    rejected = RejectedWorkerDelivery(
        stream_name="oryak:jobs",
        stream_entry_id="1000-0",
        message_digest="a" * 64,
        failure_code=QuarantineFailureCode.INVALID_MESSAGE_SCHEMA,
        job_id=None,
        original_event_id=None,
        original_schema_version="1.0",
        trace_id=uuid4().hex,
    )
    execution = SessionScopedRejectedDeliveryExecution(
        session_factory=lambda: _StubSession(),  # type: ignore[arg-type, return-value]
        acknowledger=_AcknowledgerStub(),
        clock=lambda: received_at,
        logger=logging.getLogger("ai_worker.test"),
    )
    inner = _RecordingQuarantineExecution()
    execution._build_execution = lambda session: cast(  # type: ignore[method-assign]
        QuarantineExecution,
        inner,
    )

    result = await execution.execute(rejected)

    assert result is inner.requests[0]
    assert inner.requests == [rejected.to_quarantine_request(received_at=received_at)]


@pytest.mark.asyncio
async def test_valid_schema_event_mismatch_is_quarantined() -> None:
    received_at = datetime.now(UTC)
    message = WorkerMessage.model_validate(
        {
            "schema_version": "1.0",
            "event_id": str(uuid4()),
            "event_kind": "JOB_EXECUTE",
            "job_id": str(uuid4()),
            "job_type": "OCR",
            "domain_type": "OCR_JOB",
            "domain_id": str(uuid4()),
            "attempt": 1,
            "available_at": received_at.isoformat(),
            "enqueued_at": received_at.isoformat(),
            "trace_id": uuid4().hex,
        }
    )
    delivery = WorkerDelivery(
        stream_message_id="1001-0",
        message=message,
        stream_name="oryak:jobs",
        message_digest="b" * 64,
    )
    execution = SessionScopedDeliveryExecution(
        config=_config(),
        session_factory=lambda: _StubSession(),  # type: ignore[arg-type, return-value]
        acknowledger=_AcknowledgerStub(),
        clock=lambda: received_at,
        logger=logging.getLogger("ai_worker.test"),
        ocr_provider=None,
    )
    lease_execution = _RejectedLeaseExecution()
    quarantine_execution = _RecordingQuarantineExecution()
    execution._build_execution = lambda session, *, job_type: cast(  # type: ignore[method-assign]
        LeaseAwareConsumerExecution,
        lease_execution,
    )
    execution._build_quarantine_execution = lambda session: cast(  # type: ignore[method-assign]
        QuarantineExecution,
        quarantine_execution,
    )

    result = await execution.execute(delivery)

    assert result is quarantine_execution.requests[0]
    request = quarantine_execution.requests[0]
    assert request.failure_code is QuarantineFailureCode.EVENT_MISMATCH
    assert request.stream_name == "oryak:jobs"
    assert request.stream_entry_id == "1001-0"
    assert request.message_digest == "b" * 64
    assert request.job_id == message.job_id
    assert request.original_event_id == message.event_id


# --- 조립과 종료 -----------------------------------------------------------


@pytest.mark.asyncio
async def test_build_worker_runtime_closes_only_owned_resources() -> None:
    redis_client = _RedisStub()
    engine = _engine_stub()
    original_pool = engine.sync_engine.pool

    try:
        assembled = build_worker_runtime(
            _config(),
            logger=logging.getLogger("test"),
            clock=lambda: datetime.now(UTC),
            redis_client=redis_client,  # type: ignore[arg-type]
            engine=engine,
        )

        await assembled.aclose()

        assert redis_client.closed is False
        assert engine.sync_engine.pool is original_pool
        assert assembled.registered_types == frozenset()
        assert assembled.recovery_scheduler is not None
        assert isinstance(assembled.recovery_scheduler._outbox_publisher, OutboxPublisher)
    finally:
        await engine.dispose()


class _AcknowledgerStub:
    def __init__(self) -> None:
        self.acknowledged: list[str] = []

    async def acknowledge(self, stream_message_id: str) -> None:
        self.acknowledged.append(stream_message_id)


class _RedisStub:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


def _engine_stub() -> Any:
    from sqlalchemy.ext.asyncio import create_async_engine

    return create_async_engine("postgresql+asyncpg://u:p@127.0.0.1:5432/test")


@pytest.mark.asyncio
async def test_build_worker_runtime_registers_ocr_handler_when_engine_is_provided() -> None:
    engine = _engine_stub()
    assembled = None

    try:
        assembled = build_worker_runtime(
            _config(),
            logger=logging.getLogger("test"),
            clock=lambda: datetime.now(UTC),
            ocr_engine=cast(OcrEngine, object()),
            redis_client=_RedisStub(),  # type: ignore[arg-type]
            engine=engine,
        )

        assert assembled.registered_types == frozenset(
            {
                JobType.OCR,
            }
        )
        assert assembled.recovery_scheduler is not None
    finally:
        if assembled is not None:
            await assembled.aclose()

        await engine.dispose()


def test_build_worker_runtime_rejects_multiple_ocr_sources() -> None:
    with pytest.raises(
        ValueError,
        match="ocr_engine과 ocr_provider 중 하나만 전달할 수 있습니다",
    ):
        build_worker_runtime(
            _config(),
            logger=logging.getLogger("test"),
            clock=lambda: datetime.now(UTC),
            ocr_engine=cast(OcrEngine, object()),
            ocr_provider=cast(Any, object()),
        )


def test_worker_provider_context_uses_delivery_trace_id() -> None:
    context = create_worker_provider_call_context_from_trace_id(
        trace_id="a" * 32,
        environment=DeploymentEnvironment.STAGING,
    )

    assert context.trace_id == "a" * 32
    assert context.environment is DeploymentEnvironment.STAGING
    assert context.validation_run_id is None
    assert context.validation_enabled is False


def test_create_trusted_approval_source_disabled() -> None:
    config = _config(PROTECTED_RETRIEVAL_ENABLED=False)
    with pytest.raises(RuntimeError, match="PROTECTED_RETRIEVAL_DISABLED"):
        runtime_assembly.create_trusted_approval_source(config)


def test_create_trusted_approval_source_enabled() -> None:
    config = _config(
        PROTECTED_RETRIEVAL_ENABLED=True,
        PROTECTED_DB_HOST="protected.test",
        PROTECTED_DB_NAME="protected_test",
        PROTECTED_DB_USER="protected_actor",
        PROTECTED_DB_PASSWORD="synthetic-password",
        PROTECTED_DB_CONTROL_USER="protected_controller",
        PROTECTED_DB_CONTROL_PASSWORD="synthetic-control-password",
        PROTECTED_DB_SCHEMA="synthetic_protected",
        PROTECTED_DB_ACCESS_ROLE="synthetic_protected_access",
        PROTECTED_DB_CONTROL_ROLE="synthetic_protected_control",
        PROTECTED_APPROVAL_REPOSITORY="AI-HealthCare-05/AH_05_04",
        PROTECTED_APPROVAL_BRANCH="develop",
        PROTECTED_APPROVAL_GITHUB_TOKEN="synthetic-github-token",
    )
    source = runtime_assembly.create_trusted_approval_source(config)
    assert isinstance(source, runtime_assembly.GitHubTrustedApprovalSource)
    assert source._repository == "AI-HealthCare-05/AH_05_04"
    assert source._default_branch == "develop"
    assert source._token == "synthetic-github-token"
