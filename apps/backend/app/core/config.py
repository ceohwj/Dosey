import json
import math
import os
import re
import uuid
import zoneinfo
from dataclasses import field
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

from provider_contracts.observability import DeploymentEnvironment as Env

# IDEMPOTENCY_HMAC_KEY 필드 기본값과 envs/example.prod.env·example.local.env에 공개된 예시
# 값입니다. 전부 저장소에 노출돼 있어 실제 비밀값이 아니므로, non-local 환경 기동 시 그대로
# 쓰이면 거부해야 합니다(예: local 템플릿 값을 실수로 staging 설정에 복사하는 경로 차단).
_IDEMPOTENCY_HMAC_KEY_PLACEHOLDERS = frozenset(
    {
        "not-configured-idempotency-hmac-key",
        "replace-with-random-production-idempotency-hmac-key-at-least-32-characters",
        "replace-with-random-local-idempotency-hmac-key-at-least-32-characters",
    }
)

# example 파일들의 placeholder 명명 규칙("-at-least-32-characters")과 맞춘 최소 길이입니다.
_IDEMPOTENCY_HMAC_KEY_MIN_LENGTH = 32
_GUIDE_QUERY_HMAC_KEY_VERSION_RE = re.compile(r"^guide-query-hmac-key@[1-9][0-9]*$")
_CLOSED_DEMO_CHAT_QUERY_HMAC_KEY_VERSION_RE = re.compile(r"^closed-demo-chat-query-hmac-key@[1-9][0-9]*$")

# SYNC_MUTATION response_body_snapshot 암호화 키(Fernet, 32byte urlsafe-base64)의 local
# 기본값입니다. 전부 0바이트로 만든 값이라 눈에 띄게 가짜지만 Fernet이 요구하는 형식은
# 지켜서, 실제 값을 설정하지 않은 local 환경에서도 기동은 됩니다. non-local 기동은 아래
# validator가 이 값 그대로 쓰이는 것을 거부합니다. 알고리즘 자체(Fernet)는 #311 구현의
# 임시 기본값이며, 담당 리뷰어의 암호화 envelope 검토가 끝나기 전까지 실제 운영 키를
# 이 값으로 설정해서는 안 됩니다.
_IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_PLACEHOLDER = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="


def get_default_timezone() -> tzinfo:
    # 로컬 Windows 개발 환경에 tzdata가 없어도 Asia/Seoul 기준 시간을 쓸 수 있게 하는 fallback입니다
    # (CI는 ubuntu-latest, macOS 개발 환경은 tzdata가 이미 있어서 영향 없음).
    try:
        return zoneinfo.ZoneInfo("Asia/Seoul")
    except zoneinfo.ZoneInfoNotFoundError:
        return timezone(timedelta(hours=9), name="Asia/Seoul")


def parse_timezone(value: str) -> tzinfo:
    # 배포 환경변수로 TIMEZONE="UTC" 등 문자열이 들어와도 tzinfo로 안전하게 변환합니다.
    if value.upper() == "UTC":
        return UTC
    try:
        return zoneinfo.ZoneInfo(value)
    except zoneinfo.ZoneInfoNotFoundError:
        if value == "Asia/Seoul":
            return timezone(timedelta(hours=9), name="Asia/Seoul")
        raise


def _default_storage_dir() -> str:
    resolved = Path(__file__).resolve()
    if len(resolved.parents) > 4 and resolved.parents[3].name == "apps":
        root = resolved.parents[4]
    else:
        root = resolved.parents[2]
    return os.path.join(root, "uploads", "medical_documents")


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("envs/.local.env", ".env"),
        env_file_encoding="utf-8",
        extra="allow",
    )

    ENV: Env = Env.LOCAL
    SECRET_KEY: str = f"default-secret-key{uuid.uuid4().hex}"
    TIMEZONE: tzinfo = field(default_factory=get_default_timezone)

    @field_validator("TIMEZONE", mode="before")
    @classmethod
    def _validate_timezone(cls, value: object) -> object:
        if isinstance(value, str):
            return parse_timezone(value)
        return value

    TEMPLATE_DIR: str = os.path.join(
        Path(__file__).resolve().parent.parent,
        "templates",
    )
    # 실제 의료문서 업로드 파일 저장 경로. data/는 비식별 샘플 전용이라 gitignore된 uploads/를 사용합니다.
    # backend/ 폴더 분리 이후에도 저장소 루트의 uploads/를 가리키도록 parent를 한 단계 더 올라갑니다.
    STORAGE_DIR: str = _default_storage_dir()

    DB_HOST: str
    # 평소엔 둘 다 5432로 같습니다. 호스트에 5432를 쓰는 다른 프로세스가 있어 충돌할 때만
    # DB_EXPOSE_PORT(호스트 매핑 포트)를 바꾸면 되고, DB_PORT(컨테이너 내부 포트)는 그대로 둡니다.
    DB_PORT: int = 5432
    DB_EXPOSE_PORT: int = 5432
    DB_USER: str
    DB_PASSWORD: str
    DB_NAME: str
    ACCOUNT_WITHDRAWAL_CLEANUP_DB_ROLE: str = ""
    ACCOUNT_WITHDRAWAL_CLEANUP_DB_PASSWORD: str = ""
    DB_CONNECT_TIMEOUT: int = 5
    DB_CONNECTION_POOL_MAXSIZE: int = 10
    SQLALCHEMY_ECHO: bool = False

    COOKIE_DOMAIN: str = "localhost"

    # 팀 로컬 개발 기준 Frontend origin입니다.
    # 여러 origin을 허용해야 하면 콤마로 구분합니다.
    CORS_ALLOWED_ORIGINS: str = "http://localhost:5173"

    @property
    def cors_allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]

    JWT_ALGORITHM: str = "HS256"
    # PR #404 리뷰(남한솔): Frontend에 refresh/retry 흐름이 아직 없어 10분으로 줄이면
    # 사용자가 자주 재로그인해야 한다. Frontend가 그 흐름(+single-flight refresh)을
    # 구현한 뒤 별도 PR에서 단축한다 — 이번 PR은 기존 60분을 유지한다.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # 이 값은 로그인 시점부터의 절대 상한이다. refresh rotation은 매 사용마다 jti만
    # 교체하고 이 exp는 그대로 유지하므로(RefreshToken.rotate 참고), 계속 활동해도
    # 세션이 무기한 연장되지 않는다.
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 7 * 24 * 60
    JWT_LEEWAY: int = 5

    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    # 같은 사용자가 재설정을 반복 요청해 password_reset_token row가 무제한으로 쌓이거나
    # 이메일이 스팸으로 반복 발송되지 않도록 하는 최소한의 안전장치다. 정교한 분당·시간당
    # rate limit은 이번 범위에 포함하지 않는다(PD-206 제외 범위).
    PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS: int = 60
    # PR #404 리뷰(권가빈): 존재하는 계정(추가 INSERT)과 존재하지 않는 계정(조회만) 경로의
    # 처리시간 차이로 계정 존재 여부가 새는 걸 막기 위해, request_password_reset()이 이
    # 목표 시각까지 응답을 늦춘다. CI(scripts/measure_password_reset_timing.py, Linux 러너
    # 기준) 실측 결과 가장 느린 경로도 p99 4ms·최대 14ms 수준이라, 여기에 여유를 두고
    # 0.03초(30ms)로 잡았다 — 사용자 체감에는 영향 없는 수준이면서 관측된 차이보다 충분히
    # 크다. 동시 부하가 심해 커넥션 풀 대기가 지배적인 상황에서는 이 값을 넘는 응답이 생길
    # 수 있고, 그 구간의 잔존 신호는 알려진 리스크로 남겨둔다(계약 문서 참고).
    PASSWORD_RESET_RESPONSE_TARGET_SECONDS: float = 0.03

    EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES: int = 30
    EMAIL_VERIFICATION_REQUEST_COOLDOWN_SECONDS: int = 60
    EMAIL_VERIFICATION_RESPONSE_TARGET_SECONDS: float = 0.03
    SIGNUP_EMAIL_VERIFICATION_REQUIRED: bool = False

    # 이메일 발송 Provider는 배포 환경변수로 선택합니다. 기본값은 저장·로그 없이 아무것도
    # 보내지 않는 noop입니다. SMTP 실제 발송은 필수 설정과 TLS를 통과한 경우에만 활성화합니다.
    EMAIL_PROVIDER: str = "noop"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_TIMEOUT_SECONDS: float = 10.0

    # idempotency-v1.md: 원문 Idempotency-Key는 저장하지 않고 versioned HMAC만 저장합니다.
    # key rotation은 IDEMPOTENCY_HMAC_RETIRED_KEYS에 직전 key를 version과 함께 보존해
    # TTL 안의 retry가 기존 레코드를 찾을 수 있게 합니다. 물리 secret 관리는 배포 Secret으로만 처리합니다.
    # 기본값은 프로세스마다 값이 달라지면 안 됩니다 — 서버 재시작이나 여러 Backend 인스턴스가 같은
    # Idempotency-Key를 서로 다른 HMAC으로 계산하면 기존 레코드를 찾지 못해 중복 Job·Outbox가 생깁니다.
    # 그래서 uuid4() 같은 프로세스별 난수 대신 안정적인 placeholder 문자열을 쓰고, production 기동은
    # 아래 validator가 이 placeholder·빈 값으로 시작하지 못하게 막습니다.
    #
    # 운영 주의: 이 키를 교체할 때는 직전 key를 IDEMPOTENCY_HMAC_RETIRED_KEYS에
    # IDEMPOTENCY_RECORD_TTL_DAYS 이상 유지해야 합니다. 새 쓰기는 active key만 사용하고,
    # 조회는 active+retained 후보 전체로 기존 미만료 레코드를 찾습니다.
    IDEMPOTENCY_HMAC_KEY: str = "not-configured-idempotency-hmac-key"
    IDEMPOTENCY_HMAC_KEY_VERSION: str = "v1"
    # key_hmac_version -> previous HMAC key. New writes always use the active key;
    # retained keys only let requests retry records still inside IDEMPOTENCY_RECORD_TTL_DAYS.
    IDEMPOTENCY_HMAC_RETIRED_KEYS: dict[str, str] = {}
    IDEMPOTENCY_RECORD_TTL_DAYS: int = 7

    # #180 B2 query fingerprints have one active deployment-owned HMAC authority.
    # SecretStr prevents accidental repr/log exposure; consumers receive only the
    # typed dependency constructed in app.dependencies.services.
    GUIDE_QUERY_HMAC_KEY: SecretStr | None = None
    GUIDE_QUERY_HMAC_KEY_VERSION: str = "guide-query-hmac-key@1"

    # CLOSED_DEMO Chat has a separate query authority.  It must never share
    # the Guide key namespace or authenticate a free-form Chat question as a
    # Guide medication retrieval query.
    CHAT_CLOSED_DEMO_QUERY_HMAC_KEY: SecretStr | None = None
    CHAT_CLOSED_DEMO_QUERY_HMAC_KEY_VERSION: str = "closed-demo-chat-query-hmac-key@1"

    # idempotency-v1.md: SYNC_MUTATION의 response_body_snapshot은 암호화한 BYTEA로 저장합니다.
    # 알고리즘·키 관리 방식은 #311 담당 리뷰어의 암호화 envelope 검토 대상이라, 아래 값은
    # "일단 동작하는 기본값"(Fernet)입니다 — 검토 결과에 따라 값을 교체하면 되도록 별도 필드로
    # 분리해뒀습니다. IDEMPOTENCY_HMAC_KEY와 같은 이유로 로그·이슈·PR에 실제 값을 남기지 않습니다.
    IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY: str = _IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_PLACEHOLDER
    IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_VERSION: str = "v1"

    # PR #346 리뷰: key/version을 교체해도 아직 TTL(IDEMPOTENCY_RECORD_TTL_DAYS)이 남은 기존
    # snapshot을 계속 복호화(replay)할 수 있도록 유지하는 retired key ring입니다
    # (`encryption_key_version -> key`). 새 쓰기(encrypt)는 절대 여기 값을 쓰지 않고 항상 위
    # active key만 사용합니다 — 여기는 오직 과거에 쓰인 key를 만료 시점까지 보관하는 용도입니다.
    IDEMPOTENCY_SNAPSHOT_ENCRYPTION_RETIRED_KEYS: dict[str, str] = {}

    @field_validator("IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY", mode="after")
    @classmethod
    def _validate_idempotency_snapshot_encryption_key_format(cls, value: str) -> str:
        # 값 자체가 Fernet이 요구하는 32byte urlsafe-base64 키가 아니면, non-local 여부와
        # 무관하게 기동 시점에 바로 드러나야 한다(런타임 첫 암호화 호출까지 미루지 않는다).
        try:
            Fernet(value.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise ValueError(
                "IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY must be a valid Fernet key (32 bytes, urlsafe-base64-encoded)"
            ) from exc
        return value

    @field_validator("IDEMPOTENCY_SNAPSHOT_ENCRYPTION_RETIRED_KEYS", mode="after")
    @classmethod
    def _validate_idempotency_snapshot_encryption_retired_keys_format(cls, value: dict[str, str]) -> dict[str, str]:
        for version, retired_key in value.items():
            try:
                Fernet(retired_key.encode("utf-8"))
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    "IDEMPOTENCY_SNAPSHOT_ENCRYPTION_RETIRED_KEYS"
                    f"[{version!r}] must be a valid Fernet key (32 bytes, urlsafe-base64-encoded)"
                ) from exc
        return value

    @field_validator("IDEMPOTENCY_HMAC_KEY", mode="after")
    @classmethod
    def _strip_idempotency_hmac_key(cls, value: str) -> str:
        # 검증(validate_idempotency_hmac_key_configured)과 실제 HMAC 계산
        # (job_intake.py의 compute_key_hmac 호출)이 항상 같은 값을 보도록, 필드 자체를
        # 정규화합니다. 앞뒤 공백만 다른 값이 인스턴스마다 주입되면(K8s secret, YAML
        # quoting 차이 등) 검증은 통과해도 실제 digest가 달라져 기존 레코드를 못 찾습니다.
        return value.strip()

    @field_validator("IDEMPOTENCY_HMAC_KEY_VERSION", mode="after")
    @classmethod
    def _strip_idempotency_hmac_key_version(cls, value: str) -> str:
        return value.strip()

    @field_validator("GUIDE_QUERY_HMAC_KEY_VERSION", mode="after")
    @classmethod
    def _validate_guide_query_hmac_key_version(cls, value: str) -> str:
        normalized = value.strip()
        if _GUIDE_QUERY_HMAC_KEY_VERSION_RE.fullmatch(normalized) is None:
            raise ValueError("GUIDE_QUERY_HMAC_KEY_VERSION must use guide-query-hmac-key@<positive-integer>")
        return normalized

    @field_validator("CHAT_CLOSED_DEMO_QUERY_HMAC_KEY_VERSION", mode="after")
    @classmethod
    def _validate_closed_demo_chat_query_hmac_key_version(cls, value: str) -> str:
        normalized = value.strip()
        if _CLOSED_DEMO_CHAT_QUERY_HMAC_KEY_VERSION_RE.fullmatch(normalized) is None:
            raise ValueError(
                "CHAT_CLOSED_DEMO_QUERY_HMAC_KEY_VERSION must use closed-demo-chat-query-hmac-key@<positive-integer>"
            )
        return normalized

    @field_validator("IDEMPOTENCY_HMAC_RETIRED_KEYS", mode="before")
    @classmethod
    def _normalize_idempotency_hmac_retired_keys(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value

        normalized: dict[str, str] = {}
        for raw_version, raw_key in value.items():
            version = str(raw_version).strip()
            if version in normalized:
                raise ValueError("IDEMPOTENCY_HMAC_RETIRED_KEYS must not contain duplicate versions after trimming")
            normalized[version] = str(raw_key).strip()
        return normalized

    # app/services/guide_ai 및 chat_ai 연동용 OpenAI 설정.
    # CI의 test 잡 env에는 OPENAI_API_KEY가 없어서 필수값(DB_*처럼)으로 두면 전체 테스트가 깨집니다.
    # 실제 키가 없으면 OpenAI 호출 시점에만 401 -> 500으로 실패하도록 placeholder 기본값을 둡니다.
    OPENAI_API_KEY: str = "sk-not-configured"
    OPENAI_MODEL: str = "gpt-4o"
    OPENAI_TIMEOUT_SECONDS: float = 20.0
    GUIDE_RUNTIME_ENABLED: bool = False
    GUIDE_RUNTIME_BOOTSTRAP_FACTORY: str = ""
    CHAT_HISTORY_CONTEXT_ENABLED: bool = False
    CHAT_CLOSED_DEMO_RAG_ENABLED: bool = False
    CHAT_CITATION_RAG_ENABLED: bool = False
    CHAT_CITATION_RAG_EMBEDDING_CACHE_PATH: str = ""
    CHAT_CITATION_RAG_WARMUP_NLI: bool = True
    CHAT_CITATION_RAG_TOP_K: int = 5
    CHAT_CITATION_RAG_MIN_DENSE_SCORE: float = 0.50
    CHAT_CITATION_RAG_RERANK_ENABLED: bool = True
    CHAT_CITATION_RAG_RERANK_MODEL: str = "gpt-4o-mini"
    CHAT_CITATION_RAG_RERANK_POOL_SIZE: int = 15
    CHAT_CITATION_RAG_RERANK_TIMEOUT_SECONDS: float = 8.0
    SOURCE591_STAGING_DB_HOST: str = ""
    SOURCE591_STAGING_DB_PORT: int = 5432
    SOURCE591_CONSUMER_PASSWORD: SecretStr | None = None
    RELEASE_VALIDATION_ALLOWED: bool = False

    @model_validator(mode="after")
    def validate_guide_runtime_bootstrap(self) -> "Config":
        if not self.GUIDE_RUNTIME_ENABLED:
            return self
        path = self.GUIDE_RUNTIME_BOOTSTRAP_FACTORY.strip()
        if path.count(":") != 1 or any(not part.strip() for part in path.split(":")):
            raise ValueError(
                "GUIDE_RUNTIME_BOOTSTRAP_FACTORY must be module.path:factory when GUIDE_RUNTIME_ENABLED=true"
            )
        self.GUIDE_RUNTIME_BOOTSTRAP_FACTORY = path
        return self

    TRACK_C_SAFETY_DEMO_ENABLED: bool = False
    TRACK_C_SAFETY_DEMO_STARTS_AT: datetime | None = None
    TRACK_C_SAFETY_DEMO_EXPIRES_AT: datetime | None = None
    TRACK_C_SAFETY_DEMO_USER_IDS: frozenset[uuid.UUID] = frozenset()

    @model_validator(mode="after")
    def validate_track_c_safety_demo(self) -> "Config":
        if not self.TRACK_C_SAFETY_DEMO_ENABLED:
            return self
        if self.ENV is not Env.LOCAL:
            raise ValueError("TRACK_C_SAFETY_DEMO_ENABLED is allowed only in local environment")
        start, end = self.TRACK_C_SAFETY_DEMO_STARTS_AT, self.TRACK_C_SAFETY_DEMO_EXPIRES_AT
        if start is None or end is None or start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError("Track C demo requires timezone-aware start and expiry")
        if not timedelta(0) < end - start <= timedelta(days=7):
            raise ValueError("Track C demo window must be positive and at most seven days")
        if not self.TRACK_C_SAFETY_DEMO_USER_IDS:
            raise ValueError("Track C demo requires an explicit synthetic-user allowlist")
        return self

    @field_validator("OPENAI_MODEL", mode="after")
    @classmethod
    def validate_openai_model(cls, value: str) -> str:
        normalized = value.strip()
        if normalized != "gpt-4o":
            raise ValueError("OPENAI_MODEL must be gpt-4o")
        return normalized

    # medication-identification-v1.md "공개 게이트": RAG-11 UI·RAG-12 Preflight·E2E·외부 승인 전에는
    # 실제 사용자 트래픽에 Candidate 조회·확정·거절 API를 공개하지 않습니다. 명시적으로 활성화하지
    # 않은 환경에서는 GET/confirm/reject가 503으로 fail-closed됩니다.
    PUBLIC_TRACK_F_ENABLED: bool = False

    @model_validator(mode="after")
    def validate_closed_demo_chat_rag_scope(self) -> "Config":
        """Keep the closed-demo composition out of shared and public runtime."""
        if not self.CHAT_CLOSED_DEMO_RAG_ENABLED:
            return self
        if self.ENV is not Env.LOCAL:
            raise ValueError("CHAT_CLOSED_DEMO_RAG_ENABLED is allowed only in local environment")
        if self.PUBLIC_TRACK_F_ENABLED:
            raise ValueError("CHAT_CLOSED_DEMO_RAG_ENABLED requires PUBLIC_TRACK_F_ENABLED=false")
        return self

    @model_validator(mode="after")
    def validate_chat_citation_rag_scope(self) -> "Config":
        """Restrict opt-in app-DB claim-citation RAG + NLI warmup to isolated local runtime."""
        if not 1 <= self.CHAT_CITATION_RAG_TOP_K <= 5:
            raise ValueError("CHAT_CITATION_RAG_TOP_K must be between 1 and 5")
        if not 0.0 <= self.CHAT_CITATION_RAG_MIN_DENSE_SCORE <= 1.0:
            raise ValueError("CHAT_CITATION_RAG_MIN_DENSE_SCORE must be in [0, 1]")
        if not 1 <= self.CHAT_CITATION_RAG_RERANK_POOL_SIZE <= 20:
            raise ValueError("CHAT_CITATION_RAG_RERANK_POOL_SIZE must be between 1 and 20")
        if (
            not math.isfinite(self.CHAT_CITATION_RAG_RERANK_TIMEOUT_SECONDS)
            or self.CHAT_CITATION_RAG_RERANK_TIMEOUT_SECONDS <= 0
        ):
            raise ValueError("CHAT_CITATION_RAG_RERANK_TIMEOUT_SECONDS must be a positive finite number")
        if not self.CHAT_CITATION_RAG_ENABLED:
            return self
        if self.ENV is not Env.LOCAL:
            raise ValueError("CHAT_CITATION_RAG_ENABLED is allowed only in local environment")
        if self.PUBLIC_TRACK_F_ENABLED:
            raise ValueError("CHAT_CITATION_RAG_ENABLED requires PUBLIC_TRACK_F_ENABLED=false")
        if self.CHAT_CLOSED_DEMO_RAG_ENABLED:
            raise ValueError("CHAT_CITATION_RAG_ENABLED cannot be combined with CHAT_CLOSED_DEMO_RAG_ENABLED")
        return self

    GUIDE_CLOSED_DEMO_RAG_ENABLED: bool = False
    GUIDE_CLOSED_DEMO_RAG_ALLOW_AUTHENTICATED_USERS: bool = False
    GUIDE_CLOSED_DEMO_RAG_USER_IDS: str | frozenset[uuid.UUID] = frozenset()
    GUIDE_CLOSED_DEMO_RAG_STARTS_AT: datetime | None = None
    GUIDE_CLOSED_DEMO_RAG_EXPIRES_AT: datetime | None = None

    @field_validator("GUIDE_CLOSED_DEMO_RAG_USER_IDS", mode="after")
    @classmethod
    def parse_guide_closed_demo_user_ids(cls, value: object) -> frozenset[uuid.UUID]:
        if value is None or value == "":
            return frozenset()
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return frozenset()
            if trimmed.startswith("[") and trimmed.endswith("]"):
                try:
                    raw_items = json.loads(trimmed)
                    if isinstance(raw_items, list):
                        return frozenset(uuid.UUID(str(item).strip()) for item in raw_items if str(item).strip())
                except Exception as exc:
                    raise ValueError(f"Invalid GUIDE_CLOSED_DEMO_RAG_USER_IDS JSON list: {exc}") from exc
            parts = [p.strip() for p in trimmed.split(",") if p.strip()]
            return frozenset(uuid.UUID(p) for p in parts)
        if isinstance(value, (set, frozenset, list, tuple)):
            return frozenset(uuid.UUID(str(item)) if not isinstance(item, uuid.UUID) else item for item in value)
        raise ValueError("Invalid format for GUIDE_CLOSED_DEMO_RAG_USER_IDS")

    @model_validator(mode="after")
    def validate_guide_closed_demo_rag_scope(self) -> "Config":
        """Keep Guide closed-demo composition strictly within time-limited and allowlisted bounds."""
        if not self.GUIDE_CLOSED_DEMO_RAG_ENABLED:
            return self
        if self.PUBLIC_TRACK_F_ENABLED:
            raise ValueError("GUIDE_CLOSED_DEMO_RAG_ENABLED requires PUBLIC_TRACK_F_ENABLED=false")
        if self.GUIDE_RUNTIME_ENABLED:
            raise ValueError("GUIDE_CLOSED_DEMO_RAG_ENABLED requires GUIDE_RUNTIME_ENABLED=false")
        start = self.GUIDE_CLOSED_DEMO_RAG_STARTS_AT
        end = self.GUIDE_CLOSED_DEMO_RAG_EXPIRES_AT
        if start is None or end is None or start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError("Guide closed demo requires timezone-aware start and expiry")
        if not timedelta(0) < end - start <= timedelta(days=7):
            raise ValueError("Guide closed demo window must be positive and at most seven days")
        if not self.GUIDE_CLOSED_DEMO_RAG_ALLOW_AUTHENTICATED_USERS and not self.GUIDE_CLOSED_DEMO_RAG_USER_IDS:
            raise ValueError("Guide closed demo requires an explicit allowlist")
        return self

    # EXT-PRIV-001 삭제·보존 정책 승인 전 실제 사용자에게 회원탈퇴 요청 접수 API를 공개하지 않습니다.
    # 명시적으로 활성화하지 않은 환경에서는 요청 접수 전 503으로 fail-closed됩니다.
    ACCOUNT_WITHDRAWAL_REQUEST_ENABLED: bool = False

    @model_validator(mode="after")
    def validate_account_withdrawal_cleanup_credentials(self) -> "Config":
        if self.ENV is Env.LOCAL or not self.ACCOUNT_WITHDRAWAL_REQUEST_ENABLED:
            return self
        if (
            not self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_ROLE.strip()
            or not self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_PASSWORD.strip()
        ):
            raise ValueError(
                "ACCOUNT_WITHDRAWAL_CLEANUP_DB_ROLE and ACCOUNT_WITHDRAWAL_CLEANUP_DB_PASSWORD "
                "are required when account withdrawal is enabled outside local"
            )
        return self

    # 코드 기본값은 기존 CLOVA OCR 폴백을 유지하고, 로컬 템플릿(envs/example.local.env)에서
    # openai_vision(gpt-4o)을 명시 활성화합니다.
    OCR_PROVIDER: Literal["clova", "openai_vision"] = "clova"
    OCR_VISION_MODEL: str = "gpt-4o"
    OCR_VISION_TIMEOUT_SECONDS: float = 30.0
    CLOVA_OCR_INVOKE_URL: str = ""
    CLOVA_OCR_SECRET: str = ""
    CLOVA_OCR_TIMEOUT_SECONDS: float = 20.0

    # OCR 결과를 OpenAI Structured Outputs로 구조화할지 결정합니다.
    # 명시적으로 활성화하지 않은 환경에서는 외부 LLM에 OCR 원문을 전달하지 않고
    # 기존 규칙 기반 구조화기를 사용합니다.
    OCR_STRUCTURE_LLM_ENABLED: bool = False
    # #458 OCR 안내·재동의 버전. 확정 전 빈 값은 동의 Gate에서 차단됩니다.
    OCR_CONSENT_POLICY_VERSION: str = ""

    # Guide·Chat과 독립적으로 OCR 구조화 모델을 변경할 수 있게 분리합니다.
    # 이 값들은 OCR_STRUCTURE_LLM_ENABLED=true일 때만 사용됩니다.
    OCR_STRUCTURE_MODEL: str = "gpt-4o-mini"
    OCR_STRUCTURE_TIMEOUT_SECONDS: float = 30.0
    # OCR 동기 요청 전체 deadline입니다. 개별 Provider timeout의 상한이 아니라
    # 요청 시작부터 응답 생성까지의 monotonic 예산입니다.
    OCR_REQUEST_DEADLINE_SECONDS: float = 60.0

    # 파일 읽기·구조화·필드 저장 등 Provider 호출 밖 로컬 처리 예약입니다.
    # 기동 검증에만 사용하고 런타임 timeout으로는 쓰지 않습니다.
    OCR_LOCAL_PROCESSING_RESERVE_SECONDS: float = 3.0

    # 실패 상태 저장과 응답 생성에 남겨두는 여유입니다.
    OCR_RESPONSE_MARGIN_SECONDS: float = 5.0

    # 비동기 OCR 접수 후 Publisher/Worker까지 전달되지 못한 PENDING placeholder가
    # 같은 문서를 영구히 잠그지 않도록, 이 시간 이후의 PENDING은 새 접수를 막지 않습니다.
    OCR_PENDING_ACTIVE_WINDOW_SECONDS: float = 300.0

    @model_validator(mode="after")
    def validate_chat_history_environment(self) -> "Config":
        if self.CHAT_HISTORY_CONTEXT_ENABLED and self.ENV not in {Env.LOCAL, Env.PRODUCTION}:
            raise ValueError("CHAT_HISTORY_CONTEXT_ENABLED is allowed only in local and production environments")
        if self.RELEASE_VALIDATION_ALLOWED and self.ENV is not Env.LOCAL:
            raise ValueError("RELEASE_VALIDATION_ALLOWED is allowed only in local environment")
        return self

    @field_validator("EMAIL_PROVIDER", mode="after")
    @classmethod
    def validate_email_provider(cls, value: str) -> str:
        normalized = value.lower().strip()
        if normalized not in {"noop", "smtp"}:
            raise ValueError("EMAIL_PROVIDER must be either 'noop' or 'smtp'")
        return normalized

    @model_validator(mode="after")
    def validate_smtp_configuration(self) -> "Config":
        if self.EMAIL_PROVIDER != "smtp":
            return self

        if not self.SMTP_USE_TLS:
            raise ValueError("SMTP_USE_TLS=false is not allowed")

        required_fields = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM_EMAIL")
        missing = [name for name in required_fields if not getattr(self, name).strip()]
        if missing:
            raise ValueError(f"SMTP configuration is required when EMAIL_PROVIDER=smtp: {', '.join(missing)}")
        if self.ENV is not Env.LOCAL:
            placeholders = [name for name in required_fields if getattr(self, name).strip().startswith("replace-with-")]
            if placeholders:
                raise ValueError(
                    "SMTP configuration must use real values outside local environment: " + ", ".join(placeholders)
                )
        if self.SMTP_PORT <= 0:
            raise ValueError("SMTP_PORT must be positive")
        if not math.isfinite(self.SMTP_TIMEOUT_SECONDS) or self.SMTP_TIMEOUT_SECONDS <= 0:
            raise ValueError("SMTP_TIMEOUT_SECONDS must be a positive finite number")
        return self

    @model_validator(mode="after")
    def validate_signup_email_verification_gate(self) -> "Config":
        if self.SIGNUP_EMAIL_VERIFICATION_REQUIRED and self.ENV is not Env.LOCAL and self.EMAIL_PROVIDER == "noop":
            raise ValueError(
                "SIGNUP_EMAIL_VERIFICATION_REQUIRED=true requires an approved non-noop email provider "
                "outside local environment"
            )
        return self

    @model_validator(mode="after")
    def validate_idempotency_hmac_key_configured(self) -> "Config":
        self._validate_idempotency_hmac_version(
            "IDEMPOTENCY_HMAC_KEY_VERSION",
            self.IDEMPOTENCY_HMAC_KEY_VERSION,
        )
        if self.IDEMPOTENCY_HMAC_KEY_VERSION in self.IDEMPOTENCY_HMAC_RETIRED_KEYS:
            raise ValueError("IDEMPOTENCY_HMAC_KEY_VERSION must not also appear in IDEMPOTENCY_HMAC_RETIRED_KEYS")

        retired_values = tuple(self.IDEMPOTENCY_HMAC_RETIRED_KEYS.values())
        if self.IDEMPOTENCY_HMAC_KEY in retired_values:
            raise ValueError("IDEMPOTENCY_HMAC_KEY must not also appear in IDEMPOTENCY_HMAC_RETIRED_KEYS")
        if len(set(retired_values)) != len(retired_values):
            raise ValueError("IDEMPOTENCY_HMAC_RETIRED_KEYS must not contain duplicate key values")

        for version, retired_key in self.IDEMPOTENCY_HMAC_RETIRED_KEYS.items():
            self._validate_idempotency_hmac_version("IDEMPOTENCY_HMAC_RETIRED_KEYS version", version)
            self._validate_idempotency_hmac_key_value(
                "IDEMPOTENCY_HMAC_RETIRED_KEYS",
                retired_key,
                require_real=self.ENV is not Env.LOCAL,
            )

        self._validate_idempotency_hmac_key_value(
            "IDEMPOTENCY_HMAC_KEY",
            self.IDEMPOTENCY_HMAC_KEY,
            require_real=self.ENV is not Env.LOCAL,
        )
        return self

    @staticmethod
    def _validate_idempotency_hmac_version(field_name: str, value: str) -> None:
        if not value:
            raise ValueError(f"{field_name} must not be empty")
        if len(value) > 20:
            raise ValueError(f"{field_name} must be at most 20 characters")

    @staticmethod
    def _validate_idempotency_hmac_key_value(field_name: str, value: str, *, require_real: bool) -> None:
        if not value:
            raise ValueError(f"{field_name} must not be empty")
        if require_real and value in _IDEMPOTENCY_HMAC_KEY_PLACEHOLDERS:
            raise ValueError(f"{field_name} must be set to a real secret outside local environment")
        if require_real and len(value) < _IDEMPOTENCY_HMAC_KEY_MIN_LENGTH:
            raise ValueError(
                f"{field_name} must be at least {_IDEMPOTENCY_HMAC_KEY_MIN_LENGTH} characters outside local environment"
            )

    @model_validator(mode="after")
    def validate_idempotency_snapshot_encryption_key_configured(self) -> "Config":
        if self.ENV is not Env.LOCAL and self.IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY == (
            _IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_PLACEHOLDER
        ):
            raise ValueError(
                "IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY must be set to a real secret outside local environment"
            )
        return self

    @model_validator(mode="after")
    def validate_idempotency_snapshot_encryption_retired_keys_disjoint_from_active(self) -> "Config":
        # PR #346 리뷰: 같은 version 문자열이 active key와 retired key 양쪽에 배포되면 어느
        # key로 복호화해야 할지 모호해진다 — 운영 절차로 강제하지 않고 기동 시점에 바로 막는다.
        if self.IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_VERSION in self.IDEMPOTENCY_SNAPSHOT_ENCRYPTION_RETIRED_KEYS:
            raise ValueError(
                "IDEMPOTENCY_SNAPSHOT_ENCRYPTION_KEY_VERSION must not also appear in "
                "IDEMPOTENCY_SNAPSHOT_ENCRYPTION_RETIRED_KEYS"
            )
        return self

    @model_validator(mode="after")
    def validate_idempotency_record_ttl_days(self) -> "Config":
        # 0 이하 값이 들어오면 레코드가 저장 즉시(또는 그 전에) 만료돼 재조회에서 항상 걸러지므로,
        # 멱등성 자체가 조용히 무력화됩니다. 환경 구분 없이 항상 막습니다.
        if self.IDEMPOTENCY_RECORD_TTL_DAYS <= 0:
            raise ValueError("IDEMPOTENCY_RECORD_TTL_DAYS must be a positive number of days")
        return self

    def _database_url_for(self, *, username: str, password: str) -> str:
        # URL.create()를 사용하면 비밀번호에 @, /, % 같은 문자가 있어도
        # 연결 문자열이 깨지지 않습니다.
        url = URL.create(
            drivername="postgresql+asyncpg",
            username=username,
            password=password,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
        )

        # Alembic은 문자열 URL을 사용하므로 실제 연결 문자열로 렌더링합니다.
        return url.render_as_string(hide_password=False)

    @property
    def database_url(self) -> str:
        return self._database_url_for(username=self.DB_USER, password=self.DB_PASSWORD)

    @property
    def account_withdrawal_cleanup_database_url(self) -> str:
        if not self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_ROLE or not self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_PASSWORD:
            raise ValueError("Account withdrawal cleanup DB credentials are not configured")
        return self._database_url_for(
            username=self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_ROLE,
            password=self.ACCOUNT_WITHDRAWAL_CLEANUP_DB_PASSWORD,
        )

    @model_validator(mode="after")
    def validate_ocr_timeout_budget(self) -> "Config":
        for name, value in (
            ("OCR_REQUEST_DEADLINE_SECONDS", self.OCR_REQUEST_DEADLINE_SECONDS),
            ("OCR_LOCAL_PROCESSING_RESERVE_SECONDS", self.OCR_LOCAL_PROCESSING_RESERVE_SECONDS),
            ("OCR_RESPONSE_MARGIN_SECONDS", self.OCR_RESPONSE_MARGIN_SECONDS),
            ("OCR_PENDING_ACTIVE_WINDOW_SECONDS", self.OCR_PENDING_ACTIVE_WINDOW_SECONDS),
            ("CLOVA_OCR_TIMEOUT_SECONDS", self.CLOVA_OCR_TIMEOUT_SECONDS),
            ("OCR_STRUCTURE_TIMEOUT_SECONDS", self.OCR_STRUCTURE_TIMEOUT_SECONDS),
            ("OCR_VISION_TIMEOUT_SECONDS", self.OCR_VISION_TIMEOUT_SECONDS),
        ):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number")

        if self.OCR_PROVIDER == "openai_vision":
            if not self.OPENAI_API_KEY.strip() or self.OPENAI_API_KEY.strip() == "sk-not-configured":
                raise ValueError("OCR_PROVIDER=openai_vision requires a configured OPENAI_API_KEY")
            if not self.OCR_VISION_MODEL.strip():
                raise ValueError("OCR_PROVIDER=openai_vision requires OCR_VISION_MODEL")
            if self.ENV is not Env.LOCAL and not self.OCR_CONSENT_POLICY_VERSION.strip():
                raise ValueError("OCR_PROVIDER=openai_vision requires OCR_CONSENT_POLICY_VERSION outside local")
            required = (
                self.OCR_VISION_TIMEOUT_SECONDS
                + self.OCR_RESPONSE_MARGIN_SECONDS
                + self.OCR_LOCAL_PROCESSING_RESERVE_SECONDS
            )
        else:
            # Provider 개별 상한의 합이 전체 deadline을 채우면 로컬 처리 예산이 0이 되므로,
            # 로컬 예약과 응답 여유를 포함해 비교합니다.
            structure_timeout = self.OCR_STRUCTURE_TIMEOUT_SECONDS if self.OCR_STRUCTURE_LLM_ENABLED else 0.0
            required = (
                self.CLOVA_OCR_TIMEOUT_SECONDS
                + structure_timeout
                + self.OCR_RESPONSE_MARGIN_SECONDS
                + self.OCR_LOCAL_PROCESSING_RESERVE_SECONDS
            )

        if required > self.OCR_REQUEST_DEADLINE_SECONDS:
            raise ValueError(
                "OCR timeout budget exceeds OCR_REQUEST_DEADLINE_SECONDS: "
                f"required={required}, deadline={self.OCR_REQUEST_DEADLINE_SECONDS}"
            )

        return self


def is_guide_closed_demo_active(
    app_config: Config,
    user_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> bool:
    """Return whether the request qualifies for the internal CLOSED_DEMO Guide RAG path."""
    if not app_config.GUIDE_CLOSED_DEMO_RAG_ENABLED:
        return False
    if app_config.PUBLIC_TRACK_F_ENABLED or app_config.GUIDE_RUNTIME_ENABLED:
        return False
    user_allowed = (
        app_config.GUIDE_CLOSED_DEMO_RAG_ALLOW_AUTHENTICATED_USERS
        or user_id in app_config.GUIDE_CLOSED_DEMO_RAG_USER_IDS
    )
    if not user_allowed:
        return False
    start = app_config.GUIDE_CLOSED_DEMO_RAG_STARTS_AT
    end = app_config.GUIDE_CLOSED_DEMO_RAG_EXPIRES_AT
    if start is None or end is None or start.utcoffset() is None or end.utcoffset() is None:
        return False
    current_time = now if now is not None else datetime.now(UTC)
    return start <= current_time < end
