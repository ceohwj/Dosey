"""OpenAI Vision (gpt-4o) OCR engine implementing the shared OcrEngine contract."""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError

from ocr_runtime.medication_name_normalizer import MedicationNameNormalizer
from ocr_runtime.prescription_ocr_structurer import PrescriptionOcrStructurer, normalize_prescribed_date_text
from ocr_runtime.review_fields import EMPTY_REVIEW_FIELD_TYPES
from provider_contracts.observability import (
    Provider,
    ProviderCallContext,
    ProviderCallDescriptor,
    ProviderErrorCode,
    ProviderFailurePhase,
    ProviderOperation,
)
from provider_contracts.ocr import (
    OcrDeadline,
    OcrDeadlineExceededError,
    OcrProcessingError,
    OcrProviderConnectionError,
    OcrProviderTimeoutError,
    OcrProviderUnavailableError,
    OcrRecognitionResult,
    RecognizedField,
)
from provider_runtime.observability import (
    ProviderCallLogger,
    ProviderCallObserver,
    ProviderCallSpan,
    provider_call_logger,
)

OPENAI_VISION_ENGINE_NAME = "OPENAI_VISION"
OCR_VISION_PROMPT_VERSION = "ocr-vision-prompt-v1"
_DATE_NORMALIZATION_VERSION = "date-rule-v1"
_MAX_IMAGE_BYTES = 20 * 1024 * 1024

# Korean prescription/medication-envelope extraction prompt based on Phase A zero-shot prompt,
# with added verbatim-transcription and post-2000 birthdate exclusion rules (not yet re-run live on v1).
OCR_VISION_SYSTEM_PROMPT = """
당신은 한국어 처방전 이미지에서 복약 정보만 JSON으로 추출하는 도구입니다.

원칙:
1. 이미지에 실제로 보이는 문자만 추출하고, 보이지 않거나 판독 불가한 값은 null로 반환하세요.
2. 약품명의 오탈자를 임의로 교정하지 말고 이미지에 적힌 글자 그대로 옮겨 적으세요.
3. 환자명, 병원명, 의사명, 주소, 전화번호, 주민등록번호, 생년월일은 절대 출력하지 마세요.
4. prescribed_date는 교부일자(없으면 발행일자 또는 처방일자)만 YYYY-MM-DD 형식으로 반환하세요. 환자 생년월일(2000년 이후 출생 포함)이나 라벨이 불분명한 날짜는 절대 prescribed_date에 넣지 마세요.
5. 약품 표 아래의 복약 안내 문장, 주의사항, 조제 내역 문장은 약품 행(medications)에 절대 넣지 마세요.
6. medications는 위에서 아래 순서대로 반환하세요.
7. medication_name에는 이미지에 적힌 약품명과 함량(예: 500mg, 10mg)을 함께 넣으세요.
8. dose_value(1회 투여량 숫자 문자열), dose_unit(정·캡슐·포·mL 등), frequency_per_day(1일 투여 횟수 정수), duration_days(총 투약일수 정수), timing(복용 시점 문자열)을 분리하세요.
9. 설명 문장이나 마크다운 없이 오직 아래 스키마의 JSON 객체 하나만 출력하세요.

출력 스키마:
{
  "prescribed_date": "YYYY-MM-DD 또는 null",
  "medications": [
    {
      "medication_name": "문자열 또는 null",
      "dose_value": "문자열 또는 null",
      "dose_unit": "문자열 또는 null",
      "frequency_per_day": 정수 또는 null,
      "duration_days": 정수 또는 null,
      "timing": "문자열 또는 null"
    }
  ]
}
""".strip()

_SUPPORTED_MIME_TYPES = frozenset({"image/png", "image/jpeg"})
_CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_POSITIVE_INT_PATTERN = re.compile(r"^[1-9]\d*$")
_TEXT_FIELD_MAP: tuple[tuple[str, str], ...] = (
    ("dose_value", "DOSE_VALUE"),
    ("dose_unit", "DOSE_UNIT"),
    ("frequency_per_day", "FREQUENCY_PER_DAY"),
    ("duration_days", "DURATION_DAYS"),
    ("timing", "TIMING"),
)
_STRENGTH_SPLITTER = PrescriptionOcrStructurer()


def _fail_span(
    span: ProviderCallSpan | None,
    *,
    failure_phase: ProviderFailurePhase,
    error_code: ProviderErrorCode,
    http_status: int | None = None,
    provider_response_received: bool = False,
    model_name: str | None = None,
) -> None:
    if span is not None and not span.terminal_emitted:
        span.failed(
            failure_phase=failure_phase,
            error_code=error_code,
            http_status=http_status,
            provider_response_received=provider_response_received,
            model_name=model_name,
        )


def _clean_scalar_text(value: Any) -> str | None:
    if isinstance(value, (dict, list)):
        raise OcrProcessingError("OpenAI Vision OCR 응답 필드에 허용되지 않은 중첩 구조가 포함되었습니다.")
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text or text.lower() == "null":
        return None
    return text


def _validate_positive_int_text(value: Any) -> str | None:
    if isinstance(value, (dict, list)):
        raise OcrProcessingError("OpenAI Vision OCR 응답 필드에 허용되지 않은 중첩 구조가 포함되었습니다.")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer() or value <= 0:
            return None
        return str(int(value))
    text = str(value).strip()
    if not _POSITIVE_INT_PATTERN.fullmatch(text):
        return None
    return text


def _validate_positive_decimal_text(value: Any) -> str | None:
    text = _clean_scalar_text(value)
    if text is None:
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    if not parsed.is_finite() or parsed <= 0:
        return None
    return text


def _parse_json_payload(raw_text: str) -> dict[str, Any]:
    cleaned = _CODE_FENCE_PATTERN.sub("", raw_text.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise OcrProcessingError("OpenAI Vision OCR 응답에서 JSON 객체를 찾을 수 없습니다.")
    parsed: dict[str, Any] | None = None
    try:
        loaded = json.loads(cleaned[start : end + 1])
        if isinstance(loaded, dict):
            parsed = loaded
    except json.JSONDecodeError:
        parsed = None
    if parsed is None:
        raise OcrProcessingError("OpenAI Vision OCR 응답 JSON을 파싱할 수 없습니다.")
    if "medications" not in parsed or not isinstance(parsed["medications"], list):
        raise OcrProcessingError("OpenAI Vision OCR 응답의 medications 형식이 올바르지 않습니다.")
    for item in parsed["medications"]:
        if not isinstance(item, dict):
            raise OcrProcessingError("OpenAI Vision OCR 응답의 약품 행 형식이 올바르지 않습니다.")
    return parsed


def _extract_optional_field_value(json_key: str, raw_value: Any) -> str | None:
    if json_key in {"frequency_per_day", "duration_days"}:
        return _validate_positive_int_text(raw_value)
    if json_key == "dose_value":
        return _validate_positive_decimal_text(raw_value)
    return _clean_scalar_text(raw_value)


def _build_medication_fields(
    *,
    medication_index: int,
    item: dict[str, Any],
    normalizer: MedicationNameNormalizer,
) -> list[RecognizedField]:
    raw_name = _clean_scalar_text(item.get("medication_name"))
    optional_values: list[tuple[str, str]] = []
    for json_key, field_type in _TEXT_FIELD_MAP:
        cleaned = _extract_optional_field_value(json_key, item.get(json_key))
        if cleaned is not None:
            optional_values.append((field_type, cleaned))

    if raw_name is None and not optional_values:
        return []

    fields: list[RecognizedField] = []
    present_types: set[str] = set()

    if raw_name is not None:
        split_name, strength_text = _STRENGTH_SPLITTER._split_medication_name_and_strength(raw_name)
        normalized = normalizer.normalize(split_name)
        fields.append(
            RecognizedField(
                medication_index=medication_index,
                field_type="MEDICATION_NAME",
                raw_value=split_name,
                confidence_score=None,
                normalized_value=normalized.normalized_value,
                normalization_version=normalized.normalization_version,
                source_location=None,
            )
        )
        present_types.add("MEDICATION_NAME")
        if strength_text is not None:
            fields.append(
                RecognizedField(
                    medication_index=medication_index,
                    field_type="MEDICATION_STRENGTH",
                    raw_value=strength_text,
                    confidence_score=None,
                    normalized_value=None,
                    normalization_version=None,
                    source_location=None,
                )
            )
            present_types.add("MEDICATION_STRENGTH")
    else:
        fields.append(
            RecognizedField(
                medication_index=medication_index,
                field_type="MEDICATION_NAME",
                raw_value=None,
                confidence_score=None,
                normalized_value=None,
                normalization_version=None,
                source_location=None,
            )
        )
        present_types.add("MEDICATION_NAME")

    for field_type, value in optional_values:
        fields.append(
            RecognizedField(
                medication_index=medication_index,
                field_type=field_type,
                raw_value=value,
                confidence_score=None,
                normalized_value=None,
                normalization_version=None,
                source_location=None,
            )
        )
        present_types.add(field_type)

    for empty_type in EMPTY_REVIEW_FIELD_TYPES:
        if empty_type in present_types:
            continue
        fields.append(
            RecognizedField(
                medication_index=medication_index,
                field_type=empty_type,
                raw_value=None,
                confidence_score=None,
                source_location=None,
            )
        )

    return fields


class OpenAiVisionOcrEngine:
    """OpenAI Vision API로 처방전·약봉투 이미지를 직접 JSON으로 구조화하는 OCR 엔진."""

    def __init__(
        self,
        *,
        api_key: str,
        storage_dir: str,
        model: str = "gpt-4o",
        timeout_seconds: float = 30.0,
        client: AsyncOpenAI | None = None,
        normalizer: MedicationNameNormalizer | None = None,
        context: ProviderCallContext | None = None,
        descriptor: ProviderCallDescriptor | None = None,
        call_logger: ProviderCallLogger = provider_call_logger,
        observability_disabled: bool = False,
        consent_check: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._storage_dir = Path(storage_dir).resolve()
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._normalizer = normalizer if normalizer is not None else MedicationNameNormalizer()
        self._consent_check = consent_check
        resolved_descriptor = (
            None
            if observability_disabled
            else (
                descriptor
                or ProviderCallDescriptor(
                    provider=Provider.OPENAI,
                    operation=ProviderOperation.OCR_STRUCTURING,
                    prompt_version=OCR_VISION_PROMPT_VERSION,
                )
            )
        )
        self._observer = ProviderCallObserver(
            context=context,
            descriptor=resolved_descriptor,
            call_logger=call_logger,
            observability_disabled=observability_disabled,
        )

    async def recognize(
        self,
        *,
        object_key: str,
        file_mime_type: str,
        deadline: OcrDeadline,
    ) -> OcrRecognitionResult:
        if self._consent_check is not None:
            await self._consent_check()

        if not object_key.strip():
            raise OcrProcessingError("OCR 대상 파일 경로가 올바르지 않습니다.")

        if file_mime_type not in _SUPPORTED_MIME_TYPES:
            raise OcrProcessingError("현재 OpenAI Vision OCR은 PNG 및 JPEG 이미지만 지원합니다.")

        file_path = self._resolve_file_path(object_key)
        image_bytes = await asyncio.to_thread(self._read_image_bytes, file_path)
        request_timeout = deadline.timeout_for(self._timeout_seconds)
        if request_timeout <= 0:
            raise OcrDeadlineExceededError("OCR 요청 예산이 남아 있지 않습니다.")

        span = self._observer.start(requested_model=self._model, provider_request_id=None)
        try:
            raw_text, resolved_model = await self._call_vision_model(
                span=span,
                image_bytes=image_bytes,
                file_mime_type=file_mime_type,
                request_timeout=request_timeout,
            )
            parsed = self._parse_or_fail_span(span=span, raw_text=raw_text, resolved_model=resolved_model)
            fields = self._convert_to_fields(parsed)
        except asyncio.CancelledError:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.APPLICATION_DEADLINE,
                error_code=ProviderErrorCode.PROVIDER_CALL_ABORTED,
            )
            raise
        except BaseException:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.UNKNOWN_INTERNAL,
                error_code=ProviderErrorCode.PROVIDER_INTERNAL_FAILURE,
            )
            raise

        if span is not None:
            span.succeeded(
                model_name=resolved_model,
                provider_response_received=True,
            )
        return OcrRecognitionResult(
            raw_text="",
            raw_fields=[],
            fields=fields,
            engine_name=OPENAI_VISION_ENGINE_NAME,
            model_version=resolved_model,
            prompt_version=OCR_VISION_PROMPT_VERSION,
            llm_processing="APPLIED",
        )

    def _read_image_bytes(self, file_path: Path) -> bytes:
        try:
            if file_path.stat().st_size > _MAX_IMAGE_BYTES:
                raise OcrProcessingError("OCR 대상 이미지 크기가 허용 상한을 초과했습니다.")
            return file_path.read_bytes()
        except OcrProcessingError:
            raise
        except OSError as error:
            raise OcrProcessingError("OCR 대상 파일을 읽을 수 없습니다.") from error

    def _resolve_file_path(self, object_key: str) -> Path:
        file_path = (self._storage_dir / object_key).resolve()
        if not file_path.is_relative_to(self._storage_dir):
            raise OcrProcessingError("OCR 대상 파일 경로가 올바르지 않습니다.")
        if not file_path.is_file():
            raise OcrProcessingError("OCR 대상 파일이 존재하지 않습니다.")
        return file_path

    def _build_messages(self, *, data_url: str) -> list[dict[str, Any]]:
        return [
            {"role": "system", "content": OCR_VISION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "이 처방전 이미지의 복약 정보를 JSON으로 추출하세요."},
                    {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
                ],
            },
        ]

    async def _invoke_openai(
        self,
        *,
        data_url: str,
        request_timeout: float,
    ) -> Any:
        messages = self._build_messages(data_url=data_url)
        async with asyncio.timeout(request_timeout):
            if self._client is not None:
                client = (
                    self._client.with_options(max_retries=0) if hasattr(self._client, "with_options") else self._client
                )
                return await client.chat.completions.create(  # type: ignore[call-overload]
                    model=self._model,
                    temperature=0,
                    store=False,
                    response_format={"type": "json_object"},
                    timeout=request_timeout,
                    messages=messages,
                )
            async with AsyncOpenAI(
                api_key=self._api_key,
                timeout=request_timeout,
                max_retries=0,
            ) as owned_client:
                return await owned_client.chat.completions.create(  # type: ignore[call-overload]
                    model=self._model,
                    temperature=0,
                    store=False,
                    response_format={"type": "json_object"},
                    messages=messages,
                )

    async def _call_vision_model(
        self,
        *,
        span: ProviderCallSpan | None,
        image_bytes: bytes,
        file_mime_type: str,
        request_timeout: float,
    ) -> tuple[str, str]:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        data_url = f"data:{file_mime_type};base64,{encoded}"
        try:
            response = await self._invoke_openai(data_url=data_url, request_timeout=request_timeout)
        except (APITimeoutError, TimeoutError) as error:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.TRANSPORT_TIMEOUT,
                error_code=ProviderErrorCode.PROVIDER_TIMEOUT,
            )
            raise OcrProviderTimeoutError("OpenAI Vision OCR 응답 제한시간을 초과했습니다.") from error
        except APIConnectionError as error:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.TRANSPORT_CONNECTION,
                error_code=ProviderErrorCode.PROVIDER_CONNECTION_FAILED,
            )
            raise OcrProviderConnectionError("OpenAI Vision OCR 연결에 실패했습니다.") from error
        except RateLimitError as error:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.HTTP_STATUS,
                error_code=ProviderErrorCode.PROVIDER_RATE_LIMITED,
                http_status=429,
                provider_response_received=True,
            )
            raise OcrProviderUnavailableError("OpenAI Vision OCR 요청 한도를 초과했습니다.") from error
        except APIStatusError as error:
            status = getattr(error, "status_code", None)
            http_status = status if isinstance(status, int) else None
            if http_status is not None and http_status >= 500:
                _fail_span(
                    span,
                    failure_phase=ProviderFailurePhase.HTTP_STATUS,
                    error_code=ProviderErrorCode.PROVIDER_UNAVAILABLE,
                    http_status=http_status,
                    provider_response_received=True,
                )
                raise OcrProviderUnavailableError("OpenAI Vision OCR 서버가 일시적으로 응답하지 않습니다.") from error
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.HTTP_STATUS,
                error_code=ProviderErrorCode.PROVIDER_REQUEST_REJECTED,
                http_status=http_status,
                provider_response_received=True,
            )
            raise OcrProcessingError("OpenAI Vision OCR 요청이 거부되었습니다.") from error
        except APIError as error:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.RESPONSE_VALIDATION,
                error_code=ProviderErrorCode.PROVIDER_RESPONSE_INVALID,
                provider_response_received=True,
            )
            raise OcrProcessingError("OpenAI Vision OCR 응답을 처리할 수 없습니다.") from error

        raw_text = response.choices[0].message.content or "" if response.choices else ""
        resolved_model = response.model or self._model
        return raw_text, resolved_model

    def _parse_or_fail_span(
        self,
        *,
        span: ProviderCallSpan | None,
        raw_text: str,
        resolved_model: str,
    ) -> dict[str, Any]:
        try:
            return _parse_json_payload(raw_text)
        except OcrProcessingError:
            _fail_span(
                span,
                failure_phase=ProviderFailurePhase.RESPONSE_VALIDATION,
                error_code=ProviderErrorCode.PROVIDER_RESPONSE_INVALID,
                provider_response_received=True,
                model_name=resolved_model,
            )
            raise

    def _convert_to_fields(self, parsed: dict[str, Any]) -> list[RecognizedField]:
        raw_date = _clean_scalar_text(parsed.get("prescribed_date"))
        normalized_date = normalize_prescribed_date_text(raw_date) if raw_date is not None else None
        fields: list[RecognizedField] = [
            RecognizedField(
                medication_index=0,
                field_type="PRESCRIBED_DATE",
                raw_value=normalized_date,
                confidence_score=None,
                normalized_value=normalized_date,
                normalization_version=(_DATE_NORMALIZATION_VERSION if normalized_date is not None else None),
                source_location=None,
            )
        ]

        medication_index = 1
        for item in parsed["medications"]:
            row_fields = _build_medication_fields(
                medication_index=medication_index,
                item=item,
                normalizer=self._normalizer,
            )
            if not row_fields:
                continue
            fields.extend(row_fields)
            medication_index += 1

        return fields
