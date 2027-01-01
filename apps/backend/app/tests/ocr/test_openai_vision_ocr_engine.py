"""Unit tests for OpenAiVisionOcrEngine."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, RateLimitError

from ai_worker.adapters.clova_ocr_provider import ClovaOcrProviderAdapter
from app.services.openai_vision_ocr_engine import OpenAiVisionOcrEngine
from ocr_runtime import openai_vision_engine as vision_module
from ocr_runtime.openai_vision_engine import OCR_VISION_PROMPT_VERSION, OPENAI_VISION_ENGINE_NAME
from provider_contracts.observability import (
    DeploymentEnvironment,
    Provider,
    ProviderCallContext,
    ProviderCallDescriptor,
    ProviderOperation,
)
from provider_contracts.ocr import (
    OcrDeadline,
    OcrDeadlineExceededError,
    OcrProcessingError,
    OcrProviderConnectionError,
    OcrProviderTimeoutError,
    OcrProviderUnavailableError,
)
from provider_runtime.observability import ProviderCallLogger


class _FakeCompletions:
    def __init__(
        self,
        *,
        content: str | None = None,
        error: BaseException | None = None,
        model: str = "gpt-4o-2024-08-06",
    ):
        self._content = content
        self._error = error
        self._model = model
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            model=self._model,
            choices=[SimpleNamespace(message=SimpleNamespace(content=self._content))],
        )


def _fake_client(
    *,
    content: str | None = None,
    error: BaseException | None = None,
    model: str = "gpt-4o-2024-08-06",
) -> tuple[Any, _FakeCompletions]:
    completions = _FakeCompletions(content=content, error=error, model=model)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


def _write_png(tmp_path: Path, name: str = "sample.png") -> Path:
    path = tmp_path / name
    path.write_bytes(b"\x89PNG\r\n\x1a\nfake-image")
    return path


def _deadline(seconds: float = 10.0) -> OcrDeadline:
    return OcrDeadline.start(total_seconds=seconds, response_margin_seconds=0.0)


@pytest.mark.asyncio
async def test_openai_vision_extracts_splits_strength_and_sets_store_false(tmp_path: Path) -> None:
    _write_png(tmp_path)
    payload = {
        "prescribed_date": "2026-08-12",
        "medications": [
            {
                "medication_name": "메트포르민정 500 mg",
                "dose_value": "1",
                "dose_unit": "정",
                "frequency_per_day": 2,
                "duration_days": 30,
                "timing": "아침·저녁 식후",
            }
        ],
    }
    client, completions = _fake_client(content=json.dumps(payload, ensure_ascii=False))
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
    )

    result = await engine.recognize(
        object_key="sample.png",
        file_mime_type="image/png",
        deadline=_deadline(),
    )

    assert len(completions.calls) == 1
    assert completions.calls[0]["store"] is False
    assert result.engine_name == OPENAI_VISION_ENGINE_NAME
    assert result.model_version == "gpt-4o-2024-08-06"
    assert result.prompt_version == OCR_VISION_PROMPT_VERSION
    assert result.llm_processing == "APPLIED"
    by_key = {(f.medication_index, f.field_type): f for f in result.fields}
    assert by_key[(0, "PRESCRIBED_DATE")].raw_value == "2026-08-12"
    assert by_key[(0, "PRESCRIBED_DATE")].normalized_value == "2026-08-12"
    assert by_key[(0, "PRESCRIBED_DATE")].normalization_version == "date-rule-v1"
    # MEDICATION_NAME과 MEDICATION_STRENGTH는 계약대로 중복 없이 분리된다.
    assert by_key[(1, "MEDICATION_NAME")].raw_value == "메트포르민정"
    assert by_key[(1, "MEDICATION_STRENGTH")].raw_value == "500 mg"
    assert by_key[(1, "MEDICATION_STRENGTH")].normalized_value is None
    assert by_key[(1, "MEDICATION_STRENGTH")].normalization_version is None
    assert by_key[(1, "FREQUENCY_PER_DAY")].raw_value == "2"
    assert by_key[(1, "FREQUENCY_PER_DAY")].normalized_value is None
    assert by_key[(1, "DURATION_DAYS")].raw_value == "30"
    assert by_key[(1, "TIMING")].raw_value == "아침·저녁 식후"
    assert all(f.source_location is None for f in result.fields)


@pytest.mark.asyncio
async def test_openai_vision_preserves_unnamed_medication_row_and_clears_invalid_numbers(tmp_path: Path) -> None:
    _write_png(tmp_path)
    payload = {
        "prescribed_date": "1985-03-11",
        "medications": [
            {
                "medication_name": None,
                "dose_value": "-1",
                "dose_unit": "정",
                "frequency_per_day": 0,
                "duration_days": "30일",
                "timing": "아침 식후",
            }
        ],
    }
    client, _ = _fake_client(content=json.dumps(payload, ensure_ascii=False))
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
    )

    result = await engine.recognize(
        object_key="sample.png",
        file_mime_type="image/png",
        deadline=_deadline(),
    )

    by_key = {(f.medication_index, f.field_type): f for f in result.fields}
    assert by_key[(0, "PRESCRIBED_DATE")].raw_value is None
    assert by_key[(0, "PRESCRIBED_DATE")].normalization_version is None
    assert by_key[(1, "MEDICATION_NAME")].raw_value is None
    assert by_key[(1, "DOSE_UNIT")].raw_value == "정"
    assert by_key[(1, "TIMING")].raw_value == "아침 식후"
    assert by_key[(1, "DOSE_VALUE")].raw_value is None
    assert by_key[(1, "FREQUENCY_PER_DAY")].raw_value is None
    assert by_key[(1, "DURATION_DAYS")].raw_value is None


@pytest.mark.asyncio
async def test_openai_vision_consent_check_blocks_provider_call(tmp_path: Path) -> None:
    _write_png(tmp_path)
    client, completions = _fake_client(content='{"prescribed_date": null, "medications": []}')

    async def deny() -> None:
        raise PermissionError("CONSENT_REQUIRED")

    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
        consent_check=deny,
    )

    with pytest.raises(PermissionError, match="CONSENT_REQUIRED"):
        await engine.recognize(
            object_key="sample.png",
            file_mime_type="image/png",
            deadline=_deadline(),
        )
    assert len(completions.calls) == 0


@pytest.mark.asyncio
async def test_openai_vision_rejects_blank_key_path_escape_pdf_and_expired_deadline(tmp_path: Path) -> None:
    _write_png(tmp_path)
    client, completions = _fake_client(content='{"prescribed_date": null, "medications": []}')
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
    )

    with pytest.raises(OcrProcessingError):
        await engine.recognize(object_key="   ", file_mime_type="image/png", deadline=_deadline())

    with pytest.raises(OcrProcessingError):
        await engine.recognize(object_key="../secret.png", file_mime_type="image/png", deadline=_deadline())

    with pytest.raises(OcrProcessingError):
        await engine.recognize(object_key="sample.pdf", file_mime_type="application/pdf", deadline=_deadline())

    expired = OcrDeadline.start(total_seconds=0.0, response_margin_seconds=1.0)
    with pytest.raises(OcrDeadlineExceededError):
        await engine.recognize(object_key="sample.png", file_mime_type="image/png", deadline=expired)

    assert len(completions.calls) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected_cls"),
    [
        (APITimeoutError(request=httpx2.Request("POST", "https://api.openai.com")), OcrProviderTimeoutError),
        (APIConnectionError(request=httpx2.Request("POST", "https://api.openai.com")), OcrProviderConnectionError),
        (
            RateLimitError(
                "limit",
                response=httpx2.Response(429, request=httpx2.Request("POST", "https://api.openai.com")),
                body=None,
            ),
            OcrProviderUnavailableError,
        ),
        (
            APIStatusError(
                "err",
                response=httpx2.Response(503, request=httpx2.Request("POST", "https://api.openai.com")),
                body=None,
            ),
            OcrProviderUnavailableError,
        ),
        (
            APIStatusError(
                "bad",
                response=httpx2.Response(400, request=httpx2.Request("POST", "https://api.openai.com")),
                body=None,
            ),
            OcrProcessingError,
        ),
        (
            APIError(
                "generic",
                request=httpx2.Request("POST", "https://api.openai.com"),
                body=None,
            ),
            OcrProcessingError,
        ),
    ],
)
async def test_openai_vision_maps_provider_errors(
    tmp_path: Path, error: Exception, expected_cls: type[Exception]
) -> None:
    _write_png(tmp_path)
    client, _ = _fake_client(error=error)
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
    )

    with pytest.raises(expected_cls):
        await engine.recognize(object_key="sample.png", file_mime_type="image/png", deadline=_deadline())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw_content",
    [
        "not-json-at-all",
        '{"prescribed_date": null}',
        '{"prescribed_date": null, "medications": ["bad-row"]}',
        '{"prescribed_date": null, "medications": [{"medication_name": {"nested": 1}}]}',
    ],
)
async def test_openai_vision_rejects_malformed_json_and_schema(tmp_path: Path, raw_content: str) -> None:
    _write_png(tmp_path)
    client, _ = _fake_client(content=raw_content)
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        observability_disabled=True,
    )

    with pytest.raises(OcrProcessingError):
        await engine.recognize(object_key="sample.png", file_mime_type="image/png", deadline=_deadline())


@pytest.mark.asyncio
async def test_openai_vision_closes_span_on_cancellation(tmp_path: Path) -> None:
    _write_png(tmp_path)
    client, _ = _fake_client(error=asyncio.CancelledError())
    events: list[dict[str, Any]] = []

    class _Recorder(ProviderCallLogger):
        def __init__(self) -> None:
            pass

        def _emit(self, payload: dict[str, Any]) -> None:
            events.append(payload)

    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        client=client,
        context=ProviderCallContext(
            trace_id="a" * 32,
            validation_run_id=None,
            environment=DeploymentEnvironment.LOCAL,
            validation_enabled=False,
        ),
        descriptor=ProviderCallDescriptor(
            provider=Provider.OPENAI,
            operation=ProviderOperation.OCR_STRUCTURING,
            prompt_version=OCR_VISION_PROMPT_VERSION,
        ),
        call_logger=_Recorder(),
    )

    with pytest.raises(asyncio.CancelledError):
        await engine.recognize(object_key="sample.png", file_mime_type="image/png", deadline=_deadline())

    assert [e["event"] for e in events] == ["provider.call.started", "provider.call.failed"]
    assert events[-1]["error_code"] == "PROVIDER_CALL_ABORTED"


@pytest.mark.asyncio
async def test_openai_vision_owned_client_sets_max_retries_zero_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_png(tmp_path)
    instances: list[Any] = []
    client_stub, completions = _fake_client(content='{"prescribed_date": null, "medications": []}')

    class _OwnedClient:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.chat = client_stub.chat
            self.closed = False
            instances.append(self)

        async def __aenter__(self) -> _OwnedClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            self.closed = True

    monkeypatch.setattr(vision_module, "AsyncOpenAI", _OwnedClient)
    engine = OpenAiVisionOcrEngine(
        api_key="synthetic-key",
        storage_dir=str(tmp_path),
        observability_disabled=True,
    )
    adapter = ClovaOcrProviderAdapter(engine)
    result = await adapter.recognize(
        object_key="sample.png",
        file_mime_type="image/png",
        trace_id="c" * 32,
        deadline=_deadline().provider_path_deadline,
    )
    assert instances[0].kwargs["max_retries"] == 0
    assert instances[0].closed is True
    assert completions.calls[0]["store"] is False
    assert result.engine_name == OPENAI_VISION_ENGINE_NAME


@pytest.mark.asyncio
async def test_openai_vision_accepts_replacement_model_id_and_preserves_request_contract(tmp_path: Path) -> None:
    _write_png(tmp_path)
    payload = {
        "prescribed_date": "2026-08-12",
        "medications": [
            {
                "medication_name": "아목시실린캡슐 500mg",
                "dose_value": "1",
                "dose_unit": "캡슐",
                "frequency_per_day": 3,
                "duration_days": 5,
                "timing": "식후 30분",
            }
        ],
    }
    client, completions = _fake_client(
        content=json.dumps(payload, ensure_ascii=False),
        model="gpt-6-luna",
    )
    engine = OpenAiVisionOcrEngine(
        api_key="test-key",
        storage_dir=str(tmp_path),
        model="gpt-6-luna",
        client=client,
        observability_disabled=True,
    )

    result = await engine.recognize(
        object_key="sample.png",
        file_mime_type="image/png",
        deadline=_deadline(),
    )

    assert len(completions.calls) == 1
    call = completions.calls[0]
    assert call["model"] == "gpt-6-luna"
    assert call["store"] is False
    assert call["response_format"] == {"type": "json_object"}
    assert "stop" not in call
    image_part = call["messages"][1]["content"][1]
    assert image_part["image_url"]["detail"] == "high"
    assert result.model_version == "gpt-6-luna"
    by_key = {(f.medication_index, f.field_type): f for f in result.fields}
    assert by_key[(1, "MEDICATION_NAME")].raw_value == "아목시실린캡슐"
    assert by_key[(1, "MEDICATION_STRENGTH")].raw_value == "500mg"
