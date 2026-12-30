"""승인된 Adapter·Repository·Handler를 실행 가능한 Consumer runtime으로 조립합니다.

이 모듈은 Worker core나 도메인 Handler를 재구현하지 않고 연결만 담당합니다.
Consumer 실행과 Pending reclaim·retry·quarantine·DLQ 복구 경계를 조립합니다.
"""

import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from ai_worker.adapters.clova_ocr_provider import ClovaOcrProviderAdapter
from ai_worker.adapters.factory import create_redis_client, create_stream_adapter
from ai_worker.adapters.github_trusted_approval_source import GitHubTrustedApprovalSource
from ai_worker.adapters.openai_ocr_structurer import WorkerLlmPrescriptionStructurer
from ai_worker.adapters.postgresql_protected_retrieval import (
    PostgresqlProtectedRetrievalService,
)
from ai_worker.adapters.postgresql_protected_retrieval_control import (
    PostgresqlProtectedAuthorizationControlService,
)
from ai_worker.adapters.redis_dead_letter_stream import (
    RedisDeadLetterStreamPublisher,
)
from ai_worker.adapters.redis_stream import RedisStreamAdapter
from ai_worker.adapters.sqlalchemy_dlq_outbox_repository import (
    SqlAlchemyDlqOutboxRepository,
)
from ai_worker.adapters.sqlalchemy_job_execution_repository import SqlAlchemyJobExecutionRepository
from ai_worker.adapters.sqlalchemy_lease_heartbeat import SqlAlchemyLeaseHeartbeat
from ai_worker.adapters.sqlalchemy_ocr_consent_repository import SqlAlchemyOcrConsentRepository
from ai_worker.adapters.sqlalchemy_ocr_execution_starter import (
    SqlAlchemyOcrExecutionStarter,
)
from ai_worker.adapters.sqlalchemy_ocr_input_repository import SqlAlchemyOcrInputRepository
from ai_worker.adapters.sqlalchemy_ocr_result_store import SqlAlchemyOcrResultStore
from ai_worker.adapters.sqlalchemy_outbox_repository import SqlAlchemyOutboxRepository
from ai_worker.adapters.sqlalchemy_quarantine_repository import (
    SqlAlchemyQuarantineRepository,
)
from ai_worker.adapters.sqlalchemy_recovery_repository import (
    SqlAlchemyRecoveryRepository,
)
from ai_worker.adapters.sqlalchemy_transaction import SqlAlchemyTransaction
from ai_worker.core.config import Config
from ai_worker.core.consumer_execution import DomainExecutionStarter, LeaseAwareConsumerExecution
from ai_worker.core.consumer_runtime import ConsumerRuntime
from ai_worker.core.dispatcher import Dispatcher
from ai_worker.core.dlq import DlqOutboxPublisher
from ai_worker.core.errors import WorkerError
from ai_worker.core.event_publisher import EventPublisher
from ai_worker.core.handler import ContextAwareHandler
from ai_worker.core.job_execution import LeaseNotAcquired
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
from ai_worker.core.reconciler import PendingMessageReconciler
from ai_worker.core.recovery_observability import (
    ObservedDlqPublisher,
    ObservedPendingReconciler,
    RecoveryMetricLogger,
)
from ai_worker.core.recovery_scheduler import RecoveryScheduler
from ai_worker.core.registry import HandlerRegistry
from ai_worker.core.results import HandlerSuccess
from ai_worker.core.stream import StreamAcknowledger, WorkerDelivery
from ai_worker.schemas.messages import JobType, WorkerMessage
from ai_worker.tasks.evaluation.protected_retrieval_control import TrustedApprovalSource
from ai_worker.tasks.ocr.consent import ConsentCheckedLlmStructurer, OcrConsentGate
from ai_worker.tasks.ocr.handler import OcrHandler, OcrProvider
from ocr_runtime.clova_engine import ClovaOcrEngine
from ocr_runtime.openai_vision_engine import OCR_VISION_PROMPT_VERSION, OpenAiVisionOcrEngine
from ocr_runtime.structuring import OcrStructurer, RuleBasedPrescriptionStructurer
from provider_contracts.observability import (
    Provider,
    ProviderCallDescriptor,
    ProviderOperation,
)
from provider_contracts.ocr import OcrEngine


class Clock(Protocol):
    def __call__(self) -> datetime:
        """timezone-aware 현재 시각을 반환합니다."""
        ...


class RoutingResultStore:
    """`handler_type`으로 도메인 ResultStore를 선택합니다.

    `LeaseAwareConsumerExecution`은 ResultStore 하나만 받으므로, 도메인이 늘어날 때
    실행 계층을 바꾸지 않고 여기서 분기합니다.
    """

    def __init__(self, stores: dict[JobType, "ResultStoreLike"]) -> None:
        self._stores = dict(stores)

    async def save(
        self,
        *,
        message: WorkerMessage,
        result: HandlerSuccess,
    ) -> None:
        store = self._stores.get(result.handler_type)

        if store is None:
            # Handler는 등록됐지만 결과 저장 경계가 없는 조립 오류입니다.
            # Provider 응답이나 결과 내용을 노출하지 않는 승인된 코드로만 실패합니다.
            raise WorkerError(failure_code="INTERNAL_ERROR")

        await store.save(message=message, result=result)


class RoutingExecutionStarter:
    """도메인 시작 상태가 연결된 종류에만 해당 전이를 실행합니다."""

    def __init__(self, starters: Mapping[JobType, DomainExecutionStarter]) -> None:
        self._starters = dict(starters)

    async def start(self, *, message: WorkerMessage, started_at: datetime) -> bool:
        starter = self._starters.get(message.job_type)
        if starter is None:
            return True
        return await starter.start(message=message, started_at=started_at)


class ResultStoreLike(Protocol):
    async def save(
        self,
        *,
        message: WorkerMessage,
        result: HandlerSuccess,
    ) -> None: ...


# Handler와 저장소는 delivery의 동일 session에서 함께 조립합니다.
# runtime은 항상 context를 전달하므로 등록 대상은 ContextAwareHandler 계약을 따릅니다.
type GuideChatFactory = Callable[[AsyncSession], tuple[ContextAwareHandler, ResultStoreLike]]


def create_worker_engine(config: Config) -> AsyncEngine:
    """Worker 전용 AsyncEngine을 생성합니다."""

    engine = create_async_engine(
        config.database_url,
        echo=config.SQLALCHEMY_ECHO,
        hide_parameters=True,
        pool_size=config.DB_CONNECTION_POOL_MAXSIZE,
        connect_args={"timeout": config.DB_CONNECT_TIMEOUT},
    )
    return engine


def _create_protected_engine(config: Config, *, control: bool) -> AsyncEngine:
    """명시적으로 활성화된 plane에 대해서만 격리 engine을 생성합니다."""

    if not config.PROTECTED_RETRIEVAL_ENABLED:
        raise RuntimeError("PROTECTED_RETRIEVAL_DISABLED")
    protected_url = config.protected_control_database_url if control else config.protected_data_database_url
    application_name = "protected-retrieval-control" if control else "protected-retrieval-data"
    return create_async_engine(
        protected_url,
        echo=False,
        pool_pre_ping=True,
        poolclass=NullPool,
        connect_args={
            "timeout": config.DB_CONNECT_TIMEOUT,
            "server_settings": {"application_name": application_name},
        },
    )


def create_protected_data_engine(config: Config) -> AsyncEngine:
    """보호 데이터 작업용 단기 연결 engine을 생성합니다."""

    return _create_protected_engine(config, control=False)


def create_protected_control_engine(config: Config) -> AsyncEngine:
    """승인·권한·Dataset 제어 작업용 단기 연결 engine을 생성합니다."""

    return _create_protected_engine(config, control=True)


async def create_protected_retrieval_service(config: Config) -> PostgresqlProtectedRetrievalService:
    """Build and validate the durable protected data-plane runtime."""

    if any(
        value is None
        for value in (
            config.PROTECTED_DB_SCHEMA,
            config.PROTECTED_DB_ACCESS_ROLE,
            config.PROTECTED_DB_CONTROL_ROLE,
        )
    ):
        raise RuntimeError("PROTECTED_RETRIEVAL_CONFIG_INVALID")
    assert config.PROTECTED_DB_SCHEMA is not None
    assert config.PROTECTED_DB_ACCESS_ROLE is not None
    assert config.PROTECTED_DB_CONTROL_ROLE is not None
    service = PostgresqlProtectedRetrievalService(
        create_protected_data_engine(config),
        schema=config.PROTECTED_DB_SCHEMA.get_secret_value(),
        data_access_role=config.PROTECTED_DB_ACCESS_ROLE,
        control_role=config.PROTECTED_DB_CONTROL_ROLE,
    )
    try:
        await service.validate()
    except Exception:
        await service.close()
        raise
    return service


async def create_protected_authorization_control_service(
    config: Config,
    approval_source: TrustedApprovalSource,
) -> PostgresqlProtectedAuthorizationControlService:
    """Build and validate the durable protected control-plane runtime."""

    if any(
        value is None
        for value in (
            config.PROTECTED_DB_SCHEMA,
            config.PROTECTED_DB_ACCESS_ROLE,
            config.PROTECTED_DB_CONTROL_ROLE,
        )
    ):
        raise RuntimeError("PROTECTED_RETRIEVAL_CONFIG_INVALID")
    assert config.PROTECTED_DB_SCHEMA is not None
    assert config.PROTECTED_DB_ACCESS_ROLE is not None
    assert config.PROTECTED_DB_CONTROL_ROLE is not None
    service = PostgresqlProtectedAuthorizationControlService(
        create_protected_control_engine(config),
        schema=config.PROTECTED_DB_SCHEMA.get_secret_value(),
        data_access_role=config.PROTECTED_DB_ACCESS_ROLE,
        control_role=config.PROTECTED_DB_CONTROL_ROLE,
        approval_source=approval_source,
    )
    try:
        await service.validate()
    except Exception:
        await service.close()
        raise
    return service


def create_trusted_approval_source(config: Config) -> TrustedApprovalSource:
    """Build the production fail-closed trusted approval source."""
    if not config.PROTECTED_RETRIEVAL_ENABLED:
        raise RuntimeError("PROTECTED_RETRIEVAL_DISABLED")
    if (
        config.PROTECTED_APPROVAL_REPOSITORY is None
        or config.PROTECTED_APPROVAL_BRANCH is None
        or config.PROTECTED_APPROVAL_GITHUB_TOKEN is None
    ):
        raise RuntimeError("PROTECTED_APPROVAL_CONFIG_INVALID")
    return GitHubTrustedApprovalSource(
        repository=config.PROTECTED_APPROVAL_REPOSITORY,
        default_branch=config.PROTECTED_APPROVAL_BRANCH,
        token=config.PROTECTED_APPROVAL_GITHUB_TOKEN,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """delivery마다 새 session을 만드는 factory를 반환합니다."""

    return async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def create_clova_ocr_engine(
    config: Config,
    *,
    trace_id: str,
    consent_gate: OcrConsentGate | None = None,
) -> OcrEngine:
    """메시지의 관측 컨텍스트와 함께 실제 CLOVA OCR Engine을 조립합니다."""

    context = create_worker_provider_call_context_from_trace_id(trace_id=trace_id, environment=config.ENV)
    structurer: OcrStructurer = RuleBasedPrescriptionStructurer()
    if config.OCR_STRUCTURE_LLM_ENABLED:
        structurer = WorkerLlmPrescriptionStructurer(
            api_key=config.OPENAI_API_KEY.get_secret_value(),
            model=config.OCR_STRUCTURE_MODEL,
            timeout_seconds=config.OCR_STRUCTURE_TIMEOUT_SECONDS,
            context=context,
        )
    if consent_gate is not None and config.OCR_STRUCTURE_LLM_ENABLED:
        structurer = ConsentCheckedLlmStructurer(consent_gate, structurer)
    return ClovaOcrEngine(
        invoke_url=config.CLOVA_OCR_INVOKE_URL,
        secret_key=config.CLOVA_OCR_SECRET.get_secret_value(),
        storage_dir=config.STORAGE_DIR,
        timeout_seconds=config.CLOVA_OCR_TIMEOUT_SECONDS,
        structurer=structurer,
        context=context,
        descriptor=ProviderCallDescriptor(
            provider=Provider.CLOVA_OCR,
            operation=ProviderOperation.PRESCRIPTION_RECOGNITION,
            prompt_version=None,
        ),
    )


def create_openai_vision_ocr_engine(
    config: Config,
    *,
    trace_id: str,
    consent_gate: OcrConsentGate,
) -> OcrEngine:
    """메시지별 관측 컨텍스트와 필수 동의 검사를 포함해 OpenAI Vision OCR Engine을 조립합니다."""

    context = create_worker_provider_call_context_from_trace_id(trace_id=trace_id, environment=config.ENV)
    return OpenAiVisionOcrEngine(
        api_key=config.OPENAI_API_KEY.get_secret_value(),
        model=config.OCR_VISION_MODEL,
        storage_dir=config.STORAGE_DIR,
        timeout_seconds=config.OCR_VISION_TIMEOUT_SECONDS,
        context=context,
        descriptor=ProviderCallDescriptor(
            provider=Provider.OPENAI,
            operation=ProviderOperation.OCR_STRUCTURING,
            prompt_version=OCR_VISION_PROMPT_VERSION,
        ),
        consent_check=consent_gate.check,
    )


def create_configured_ocr_engine(
    config: Config,
    *,
    trace_id: str,
    consent_gate: OcrConsentGate | None = None,
) -> OcrEngine:
    """설정의 OCR_PROVIDER에 따라 OpenAI Vision(동의 필수) 또는 CLOVA OCR(폴백) Engine을 반환합니다."""

    if config.OCR_PROVIDER == "openai_vision":
        if consent_gate is None:
            raise RuntimeError("OcrConsentGate is required for OCR_PROVIDER=openai_vision")
        return create_openai_vision_ocr_engine(config, trace_id=trace_id, consent_gate=consent_gate)
    return create_clova_ocr_engine(config, trace_id=trace_id, consent_gate=consent_gate)


def create_ocr_provider(engine: OcrEngine) -> OcrProvider:
    """승인된 OCR engine을 Worker Provider Adapter로 감쌉니다."""

    return ClovaOcrProviderAdapter(engine, consent_engine_factory=lambda trace_id, gate: engine)


def _reject_ungated_openai_vision(_trace_id: str) -> OcrEngine:
    raise RuntimeError("OcrConsentGate is required for OCR_PROVIDER=openai_vision")


def create_clova_ocr_provider(config: Config) -> OcrProvider:
    """메시지별 trace_id로 설정된 OCR Engine을 만드는 Provider입니다."""

    return ClovaOcrProviderAdapter(
        consent_engine_factory=lambda trace_id, gate: create_configured_ocr_engine(
            config, trace_id=trace_id, consent_gate=gate
        ),
        engine_factory=(
            _reject_ungated_openai_vision
            if config.OCR_PROVIDER == "openai_vision"
            else lambda trace_id: create_configured_ocr_engine(
                config,
                trace_id=trace_id,
            )
        ),
    )


class SessionScopedDeliveryExecution:
    """delivery 하나를 자체 session 안에서 처리하고 실패를 그 경계에 격리합니다.

    한 메시지의 실패가 Consumer process를 종료시키지 않아야 하므로(#233 장애 경계),
    승인된 `WorkerError`와 예상치 못한 예외 모두 이 경계에서 흡수합니다. 메시지 원문,
    OCR 원문, Provider 응답, 내부 예외 문구는 로그에 남기지 않고 `failure_code`와
    Stream message id만 남깁니다.
    """

    def __init__(
        self,
        *,
        config: Config,
        session_factory: async_sessionmaker[AsyncSession],
        acknowledger: StreamAcknowledger,
        clock: Clock,
        logger: logging.Logger,
        ocr_provider: OcrProvider | None = None,
        guide_chat_factories: Mapping[JobType, GuideChatFactory] | None = None,
        monotonic_clock: Callable[[], float] | None = None,
    ) -> None:
        self._config = config
        self._session_factory = session_factory
        self._acknowledger = acknowledger
        self._clock = clock
        self._logger = logger
        self._ocr_provider = ocr_provider
        self._guide_chat_factories = dict(guide_chat_factories or {})
        if any(kind not in (JobType.GUIDE, JobType.CHAT) for kind in self._guide_chat_factories):
            raise ValueError("Guide/Chat factories only accept GUIDE and CHAT")
        self._monotonic_clock = monotonic_clock

    @property
    def registered_types(self) -> frozenset[JobType]:
        """조립된 Handler 종류입니다. 등록되지 않은 종류는 Provider를 호출하지 않습니다."""

        kinds = set(self._guide_chat_factories)
        if self._ocr_provider is not None:
            kinds.add(JobType.OCR)
        return frozenset(kinds)

    async def execute(self, delivery: WorkerDelivery) -> object:
        async with self._session_factory() as session:
            try:
                execution = self._build_execution(session, job_type=delivery.message.job_type)
                result = await execution.execute(delivery)

                if isinstance(result, LeaseNotAcquired) and result.rejection_reason is not None:
                    return await self._quarantine_poison_delivery(
                        session,
                        delivery=delivery,
                        failure_code=QuarantineFailureCode(
                            result.rejection_reason.value,
                        ),
                    )

                return result
            except WorkerError as error:
                self._logger.warning(
                    "worker delivery failed",
                    extra={
                        "stream_message_id": delivery.stream_message_id,
                        "failure_code": error.failure_code,
                    },
                )
                return None
            except Exception:
                # 예외 문구·traceback을 남기지 않습니다. Provider 응답이나 메시지 원문이
                # 섞여 들어갈 수 있기 때문입니다.
                self._logger.error(
                    "worker delivery failed with an unexpected error",
                    extra={
                        "stream_message_id": delivery.stream_message_id,
                        "failure_code": "INTERNAL_ERROR",
                    },
                )
                return None

    async def _quarantine_poison_delivery(
        self,
        session: AsyncSession,
        *,
        delivery: WorkerDelivery,
        failure_code: QuarantineFailureCode,
    ) -> object:
        if delivery.stream_name is None or delivery.message_digest is None:
            raise ValueError("격리에 필요한 Stream metadata가 없습니다.")

        request = QuarantineRequest(
            stream_name=delivery.stream_name,
            stream_entry_id=delivery.stream_message_id,
            message_digest=delivery.message_digest,
            failure_code=failure_code,
            job_id=delivery.message.job_id,
            original_event_id=delivery.message.event_id,
            original_schema_version=delivery.message.schema_version,
            trace_id=delivery.message.trace_id,
            received_at=self._clock(),
        )
        execution = self._build_quarantine_execution(session)

        return await execution.execute(request)

    def _build_quarantine_execution(
        self,
        session: AsyncSession,
    ) -> QuarantineExecution:
        return QuarantineExecution(
            repository=SqlAlchemyQuarantineRepository(session),
            transaction=SqlAlchemyTransaction(session),
            acknowledger=self._acknowledger,
        )

    def _execution_limits(self, job_type: JobType) -> tuple[timedelta, float]:
        """async-job-v1의 종류별 실행 상한입니다. CHAT만 45초/60초를 사용합니다."""

        if job_type is JobType.CHAT:
            return (
                self._config.chat_lease_duration,
                self._config.WORKER_CHAT_HARD_TIMEOUT_SECONDS,
            )
        return self._config.lease_duration, self._config.WORKER_HARD_TIMEOUT_SECONDS

    def _register_guide_chat(
        self,
        registry: HandlerRegistry,
        stores: dict[JobType, ResultStoreLike],
        *,
        session: AsyncSession,
        job_type: JobType,
    ) -> None:
        """이 delivery 종류의 factory만 조립합니다.

        조립에 실패한 종류는 등록하지 않고 넘어갑니다. 등록되지 않은 job_type은
        Dispatcher가 승인된 실패(INTERNAL_ERROR)로 처리하므로, lease 획득 뒤의
        기존 실패 기록·ACK 경계를 그대로 사용합니다. 예외를 밖으로 올리면 실패
        기록도 ACK도 없이 reclaim이 반복되고 다른 종류까지 막힙니다.
        """

        factory = self._guide_chat_factories.get(job_type)
        if factory is None:
            return

        try:
            handler, store = factory(session)
        except Exception:
            # 조립 예외의 원문에는 Provider 설정이나 secret이 섞일 수 있어 남기지 않습니다.
            self._logger.error(
                "guide/chat factory assembly failed",
                extra={"job_type": job_type.value, "failure_code": "INTERNAL_ERROR"},
            )
            return

        if (
            handler is None
            or handler.handler_type != job_type
            or not callable(getattr(handler, "handle", None))
            or store is None
            or not callable(getattr(store, "save", None))
        ):
            self._logger.error(
                "guide/chat factory returned an invalid binding",
                extra={"job_type": job_type.value, "failure_code": "INTERNAL_ERROR"},
            )
            return

        registry.register(handler)
        stores[job_type] = store

    def _build_execution(self, session: AsyncSession, *, job_type: JobType) -> LeaseAwareConsumerExecution:
        registry = self._build_registry(session=session)
        stores: dict[JobType, ResultStoreLike] = {}
        execution_starter = None

        if JobType.OCR in registry.registered_types:
            stores[JobType.OCR] = SqlAlchemyOcrResultStore(
                session,
                clock=self._clock,
            )
            execution_starter = RoutingExecutionStarter({JobType.OCR: SqlAlchemyOcrExecutionStarter(session)})

        self._register_guide_chat(registry, stores, session=session, job_type=job_type)

        lease_duration, hard_timeout_seconds = self._execution_limits(job_type)
        keyword_arguments = {
            "dispatcher": Dispatcher(registry),
            "result_store": RoutingResultStore(stores),
            "transaction": SqlAlchemyTransaction(session),
            "acknowledger": self._acknowledger,
            "job_repository": SqlAlchemyJobExecutionRepository(session),
            "heartbeat": SqlAlchemyLeaseHeartbeat(
                session_factory=self._session_factory,
                lease_duration=lease_duration,
                heartbeat_interval=self._config.heartbeat_interval,
                clock=self._clock,
            ),
            "lease_duration": lease_duration,
            "clock": self._clock,
            "hard_timeout_seconds": hard_timeout_seconds,
            "execution_starter": execution_starter,
        }

        if self._monotonic_clock is not None:
            keyword_arguments["monotonic_clock"] = self._monotonic_clock

        return LeaseAwareConsumerExecution(**keyword_arguments)  # type: ignore[arg-type]

    def _build_registry(self, *, session: AsyncSession | None) -> HandlerRegistry:
        registry = HandlerRegistry()

        if self._ocr_provider is None:
            # OCR engine이 조립되지 않은 배포에서는 OCR Handler를 등록하지 않습니다.
            # 등록되지 않은 job_type은 Dispatcher가 Provider 호출 없이 승인된 실패로
            # 처리합니다(HandlerNotRegisteredError -> INTERNAL_ERROR).
            return registry

        if session is not None:
            registry.register(
                OcrHandler(
                    input_repository=SqlAlchemyOcrInputRepository(session),
                    consent_gate_factory=lambda domain_id, job_id: OcrConsentGate(
                        SqlAlchemyOcrConsentRepository(self._session_factory),
                        domain_id,
                        job_id,
                        lambda: self._config.OCR_CONSENT_POLICY_VERSION,
                    ),
                    provider=self._ocr_provider,
                    clock=self._monotonic_clock if self._monotonic_clock is not None else _default_monotonic,
                    provider_budget_seconds=self._config.OCR_PROVIDER_BUDGET_SECONDS,
                    completion_budget_seconds=self._config.OCR_RESPONSE_MARGIN_SECONDS,
                )
            )

        return registry


class SessionScopedRejectedDeliveryExecution:
    """거부된 delivery마다 독립된 DB transaction으로 격리합니다."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        acknowledger: StreamAcknowledger,
        clock: Clock,
        logger: logging.Logger,
    ) -> None:
        self._session_factory = session_factory
        self._acknowledger = acknowledger
        self._clock = clock
        self._logger = logger

    async def execute(
        self,
        delivery: RejectedWorkerDelivery,
    ) -> object:
        async with self._session_factory() as session:
            execution = self._build_execution(session)

            try:
                request = delivery.to_quarantine_request(
                    received_at=self._clock(),
                )
                return await execution.execute(request)
            except Exception:
                # Redis 원문이나 예외 메시지는 로그에 포함하지 않습니다.
                self._logger.error(
                    "rejected worker delivery quarantine failed",
                    extra={
                        "stream_message_id": delivery.stream_entry_id,
                        "failure_code": delivery.failure_code.value,
                    },
                )
                return None

    def _build_execution(
        self,
        session: AsyncSession,
    ) -> QuarantineExecution:
        return QuarantineExecution(
            repository=SqlAlchemyQuarantineRepository(session),
            transaction=SqlAlchemyTransaction(session),
            acknowledger=self._acknowledger,
        )


def _default_monotonic() -> float:
    return time.monotonic()


@dataclass(frozen=True, slots=True)
class AssembledRecoveryScheduler:
    scheduler: RecoveryScheduler
    aclose: Callable[[], Awaitable[None]]


def build_recovery_scheduler(
    config: Config,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    redis_client: Redis,
    stream: RedisStreamAdapter,
    execution: SessionScopedDeliveryExecution,
    clock: Clock,
    logger: logging.Logger,
    rejected_execution: SessionScopedRejectedDeliveryExecution,
) -> AssembledRecoveryScheduler:
    """정상 Outbox 발행과 복구 Scheduler를 실제 Adapter로 조립합니다."""

    # 장기 실행하는 복구 작업은 동시에 실행되므로 AsyncSession을 공유하지 않습니다.
    recovery_session = session_factory()
    dlq_session = session_factory()

    metrics = RecoveryMetricLogger(logger)

    outbox_publisher = OutboxPublisher(
        repository=SqlAlchemyOutboxRepository(session_factory),
        event_publisher=EventPublisher(stream),
        clock=clock,
    )

    reconciler = PendingMessageReconciler(
        repository=SqlAlchemyRecoveryRepository(
            recovery_session,
        ),
        transaction=SqlAlchemyTransaction(
            recovery_session,
        ),
        stream=stream,
        executor=execution,
        consumer_name=config.RECONCILER_CONSUMER_NAME,
        min_idle_ms=config.RECONCILER_MIN_IDLE_MS,
        batch_size=config.RECONCILER_BATCH_SIZE,
        clock=clock,
        random_value=random.random,
        rejected_executor=rejected_execution,
    )

    dlq_publisher = DlqOutboxPublisher(
        repository=SqlAlchemyDlqOutboxRepository(
            dlq_session,
        ),
        transaction=SqlAlchemyTransaction(
            dlq_session,
        ),
        stream=RedisDeadLetterStreamPublisher(
            redis_client,
            stream_name=config.REDIS_DLQ_STREAM_NAME,
        ),
        alerter=metrics,
        claim_ttl=timedelta(
            seconds=config.DLQ_OUTBOX_CLAIM_TTL_SECONDS,
        ),
        clock=clock,
        random_value=random.random,
    )

    scheduler = RecoveryScheduler(
        outbox_publisher=outbox_publisher,
        reconciler=ObservedPendingReconciler(
            task=reconciler,
            metrics=metrics,
        ),
        dlq_publisher=ObservedDlqPublisher(
            task=dlq_publisher,
            metrics=metrics,
        ),
        failure_reporter=metrics,
        outbox_publisher_interval_seconds=config.OUTBOX_PUBLISHER_INTERVAL_SECONDS,
        reconciler_interval_seconds=(config.RECONCILER_INTERVAL_SECONDS),
        dlq_publisher_interval_seconds=(config.DLQ_PUBLISHER_INTERVAL_SECONDS),
    )

    async def aclose() -> None:
        await recovery_session.close()
        await dlq_session.close()

    return AssembledRecoveryScheduler(
        scheduler=scheduler,
        aclose=aclose,
    )


@dataclass(frozen=True, slots=True)
class AssembledWorkerRuntime:
    """조립된 runtime과 정상 종료 절차입니다."""

    runtime: ConsumerRuntime
    registered_types: frozenset[JobType]
    aclose: Callable[[], Awaitable[None]]
    recovery_scheduler: RecoveryScheduler | None = None


def build_worker_runtime(
    config: Config,
    *,
    logger: logging.Logger,
    clock: Clock,
    ocr_engine: OcrEngine | None = None,
    ocr_provider: OcrProvider | None = None,
    guide_chat_factories: Mapping[JobType, GuideChatFactory] | None = None,
    redis_client: Redis | None = None,
    engine: AsyncEngine | None = None,
) -> AssembledWorkerRuntime:
    """설정으로 Redis·DB·Handler를 조립한 Consumer runtime을 만듭니다.

    `ocr_engine`과 `ocr_provider`가 모두 없으면 OCR Handler를 등록하지 않습니다.
    프로세스 진입점은 `create_clova_ocr_provider()`로 실제 Provider를 만들어
    명시적으로 전달하며, 테스트에서는 Fake Engine 또는 Provider를 주입할 수 있습니다.
    """

    if ocr_engine is not None and ocr_provider is not None:
        raise ValueError("ocr_engine과 ocr_provider 중 하나만 전달할 수 있습니다.")

    resolved_ocr_provider = ocr_provider

    if resolved_ocr_provider is None and ocr_engine is not None:
        resolved_ocr_provider = create_ocr_provider(ocr_engine)

    owned_redis = redis_client is None
    owned_engine = engine is None

    resolved_redis = create_redis_client(config) if redis_client is None else redis_client
    resolved_engine = create_worker_engine(config) if engine is None else engine

    stream: RedisStreamAdapter = create_stream_adapter(config, client=resolved_redis)
    session_factory = create_session_factory(resolved_engine)

    execution = SessionScopedDeliveryExecution(
        config=config,
        session_factory=session_factory,
        acknowledger=stream,
        clock=clock,
        logger=logger,
        ocr_provider=resolved_ocr_provider,
        guide_chat_factories=guide_chat_factories,
    )
    rejected_execution = SessionScopedRejectedDeliveryExecution(
        session_factory=session_factory,
        acknowledger=stream,
        clock=clock,
        logger=logger,
    )
    assembled_recovery = build_recovery_scheduler(
        config,
        session_factory=session_factory,
        redis_client=resolved_redis,
        stream=stream,
        execution=execution,
        clock=clock,
        logger=logger,
        rejected_execution=rejected_execution,
    )

    runtime = ConsumerRuntime(
        stream=stream,
        execution=execution,
        rejected_execution=rejected_execution,
        consumer_name=config.REDIS_CONSUMER_NAME,
        batch_size=config.WORKER_CONCURRENCY,
        block_ms=config.REDIS_BLOCK_MS,
    )

    async def aclose() -> None:
        """Redis와 DB 연결을 정상 종료합니다. 소유하지 않은 자원은 닫지 않습니다."""
        await assembled_recovery.aclose()

        if owned_redis:
            await resolved_redis.aclose()

        if owned_engine:
            await resolved_engine.dispose()

    return AssembledWorkerRuntime(
        runtime=runtime,
        registered_types=execution.registered_types,
        aclose=aclose,
        recovery_scheduler=assembled_recovery.scheduler,
    )
