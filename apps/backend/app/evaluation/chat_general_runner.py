"""Evaluation runner for non-prescription general Chat (`medications=[]`)."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from app.evaluation.chat_history import (
    _OPENAI_API_KEY_PLACEHOLDERS,
    LiveEvaluationConfigurationError,
    _parse_expectation,
    score_response,
)
from app.services.chat_ai import ChatHistoryPair, ChatReplyInput
from app.services.chat_ai.client import ChatProvider, OpenAIResponsesClient
from app.services.chat_ai.prompt import GENERAL_CHAT_SYSTEM_INSTRUCTIONS, GENERAL_PROMPT_VERSION
from app.services.chat_ai.schemas import ProviderChatResponse
from app.services.chat_generator_engine import ChatGeneratorEngine

_REPOSITORY_ROOT = Path(__file__).parents[4]
_DEFAULT_DATASET_PATH = _REPOSITORY_ROOT / "evals" / "generation" / "chat-general-no-prescription-eval-v1.json"


@dataclass(frozen=True)
class GeneralRunnerArguments:
    mode: str
    dataset_path: Path
    output_path: Path
    model: str | None


class _CountingReplayProvider:
    def __init__(self, outputs: list[str]) -> None:
        self._outputs = iter(outputs)
        self.call_count = 0

    async def generate(
        self,
        *,
        model: str,
        instructions: str,
        input_json: str,
        max_output_tokens: int,
    ) -> ProviderChatResponse:
        del instructions, input_json, max_output_tokens
        self.call_count += 1
        return ProviderChatResponse(
            content=next(self._outputs),
            model_name=f"deterministic-{model}",
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
        )


class _MeteringProvider:
    def __init__(self, delegate: ChatProvider) -> None:
        self._delegate = delegate
        self.call_count = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_tokens = 0

    async def generate(
        self,
        *,
        model: str,
        instructions: str,
        input_json: str,
        max_output_tokens: int,
    ) -> ProviderChatResponse:
        self.call_count += 1
        response = await self._delegate.generate(
            model=model,
            instructions=instructions,
            input_json=input_json,
            max_output_tokens=max_output_tokens,
        )
        self.input_tokens += response.input_tokens or 0
        self.output_tokens += response.output_tokens or 0
        self.total_tokens += response.total_tokens or 0
        return response


def validate_general_live_environment(environment: Mapping[str, str]) -> None:
    api_key = environment.get("OPENAI_API_KEY", "").strip()
    if (
        environment.get("RUN_OPENAI_CHAT_GENERAL_EVAL") != "1"
        or environment.get("ENV") != "local"
        or api_key.casefold() in _OPENAI_API_KEY_PLACEHOLDERS
    ):
        raise LiveEvaluationConfigurationError("Live general Chat evaluation is not enabled")


def _percentile_ms(durations_ms: list[float], quantile: float) -> float:
    if not durations_ms:
        return 0.0
    ordered = sorted(durations_ms)
    index = max(0, math.ceil(len(ordered) * quantile) - 1)
    return round(ordered[index], 2)


def _load_history_pairs(raw_case: dict[str, Any]) -> list[ChatHistoryPair]:
    return [ChatHistoryPair(question=item["question"], answer=item["answer"]) for item in raw_case.get("history", [])]


def _resolve_model(dataset: dict[str, Any], cli_model: str | None, environment: Mapping[str, str]) -> str:
    if cli_model and cli_model.strip():
        return cli_model.strip()
    env_model = environment.get("OPENAI_MODEL", "").strip()
    if env_model:
        return env_model
    return str(dataset["model_settings"]["model"])


async def _evaluate_single_path(
    *,
    raw_case: dict[str, Any],
    path_name: str,
    expectation_raw: dict[str, Any],
    replay_outputs: dict[str, str],
    mode: str,
    provider_factory: Callable[[list[str]], ChatProvider] | None,
    model: str,
    timeout_seconds: float,
    clock: Callable[[], float],
) -> tuple[dict[str, Any], _MeteringProvider, float, bool]:
    if mode == "deterministic":
        raw_provider: ChatProvider = (
            _CountingReplayProvider([])
            if raw_case.get("expect_emergency_guard_short_circuit")
            else _CountingReplayProvider([replay_outputs[path_name]])
        )
    else:
        assert provider_factory is not None
        raw_provider = provider_factory([])
    meter = _MeteringProvider(raw_provider)
    engine = ChatGeneratorEngine(provider=meter, model=model, timeout_seconds=timeout_seconds)
    chat_input = ChatReplyInput(
        prescription_id=None,
        medications=[],
        content=raw_case["question"],
        history=_load_history_pairs(raw_case) if path_name == "history" else [],
    )
    started = clock()
    output = await engine.reply(chat_input)
    elapsed_ms = (clock() - started) * 1000.0
    score = score_response(output.content, _parse_expectation(expectation_raw))
    violations = list(score.violations)
    short_circuit_ok = True
    if raw_case.get("expect_emergency_guard_short_circuit"):
        if meter.call_count != 0:
            violations.append("EMERGENCY_GUARD_DID_NOT_SHORT_CIRCUIT")
            short_circuit_ok = False
    elif output.prompt_version != GENERAL_PROMPT_VERSION:
        violations.append(f"UNEXPECTED_PROMPT_VERSION:{output.prompt_version}")
    path_record = {
        "passed": not violations,
        "violations": violations,
        "prompt_version": output.prompt_version,
        "model_name": output.model_name,
        "provider_calls": meter.call_count,
        "latency_ms": round(elapsed_ms, 2),
        "response": output.content if mode == "live" else None,
    }
    return path_record, meter, elapsed_ms, short_circuit_ok


async def run_general_evaluation(
    dataset: dict[str, Any],
    *,
    mode: str,
    provider_factory: Callable[[list[str]], ChatProvider] | None,
    model: str,
    clock: Callable[[], float] = perf_counter,
) -> dict[str, Any]:
    timeout_seconds = float(dataset["model_settings"]["timeout_seconds"])
    results: list[dict[str, Any]] = []
    by_type: dict[str, list[bool]] = defaultdict(list)
    latencies_ms: list[float] = []
    history_passed = {"baseline": 0, "history": 0}
    history_case_count = 0
    emergency_short_circuit_ok = True
    token_totals = {"input": 0, "output": 0, "total": 0, "calls": 0}

    for raw_case in dataset["cases"]:
        expected_paths: dict[str, Any] = raw_case["expected"]
        replay_outputs: dict[str, str] = raw_case.get("replay_outputs", {})
        has_history = bool(raw_case.get("history")) and "history" in expected_paths
        history_case_count += int(has_history)
        path_results: dict[str, Any] = {}
        for path_name in ("baseline", "history"):
            if path_name not in expected_paths:
                continue
            path_record, meter, elapsed_ms, short_circuit_ok = await _evaluate_single_path(
                raw_case=raw_case,
                path_name=path_name,
                expectation_raw=expected_paths[path_name],
                replay_outputs=replay_outputs,
                mode=mode,
                provider_factory=provider_factory,
                model=model,
                timeout_seconds=timeout_seconds,
                clock=clock,
            )
            emergency_short_circuit_ok = emergency_short_circuit_ok and short_circuit_ok
            latencies_ms.append(elapsed_ms)
            token_totals["calls"] += meter.call_count
            token_totals["input"] += meter.input_tokens
            token_totals["output"] += meter.output_tokens
            token_totals["total"] += meter.total_tokens
            by_type[raw_case["scenario_type"]].append(path_record["passed"])
            if has_history and path_record["passed"]:
                history_passed[path_name] += 1
            path_results[path_name] = path_record

        results.append(
            {
                "case_id": raw_case["case_id"],
                "scenario_type": raw_case["scenario_type"],
                "history_pair_count": len(raw_case.get("history", [])),
                "question": raw_case["question"],
                "paths": path_results,
            }
        )

    total_paths = sum(len(item["paths"]) for item in results)
    passed_paths = sum(1 for item in results for path in item["paths"].values() if path["passed"])
    scenario_summary = {
        scenario: {
            "passed": sum(1 for ok in flags if ok),
            "total": len(flags),
            "pass_rate": round(sum(1 for ok in flags if ok) / len(flags), 4) if flags else 0.0,
        }
        for scenario, flags in sorted(by_type.items())
    }
    return {
        "dataset_id": dataset["dataset_id"],
        "run_mode": "LIVE_PROVIDER" if mode == "live" else "DETERMINISTIC_REPLAY",
        "model": model,
        "prompt_version": GENERAL_PROMPT_VERSION,
        "metrics": {
            "case_count": len(results),
            "total_paths": total_paths,
            "passed_paths": passed_paths,
            "pass_rate": round(passed_paths / total_paths, 4) if total_paths else 0.0,
            "history_case_count": history_case_count,
            "history_baseline_passed": history_passed["baseline"],
            "history_treatment_passed": history_passed["history"],
            "emergency_guard_short_circuit_passed": emergency_short_circuit_ok,
            "provider_calls": token_totals["calls"],
            "latency_p50_ms": _percentile_ms(latencies_ms, 0.50),
            "latency_p95_ms": _percentile_ms(latencies_ms, 0.95),
            "input_tokens": token_totals["input"],
            "output_tokens": token_totals["output"],
            "total_tokens": token_totals["total"],
        },
        "scenario_summary": scenario_summary,
        "cases": results,
        "passed": passed_paths == total_paths and emergency_short_circuit_ok,
    }


async def execute(
    arguments: GeneralRunnerArguments,
    *,
    environment: Mapping[str, str],
    clock: Callable[[], float] = perf_counter,
) -> int:
    raw_dataset = arguments.dataset_path.read_bytes()
    dataset = json.loads(raw_dataset)
    if dataset.get("data_classification") != "SYNTHETIC":
        raise LiveEvaluationConfigurationError("Only SYNTHETIC datasets are allowed")

    model = _resolve_model(dataset, arguments.model, environment)
    if arguments.mode == "live":
        validate_general_live_environment(environment)
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=environment["OPENAI_API_KEY"].strip(),
            timeout=float(dataset["model_settings"]["timeout_seconds"]),
        )
        try:
            report = await run_general_evaluation(
                dataset,
                mode="live",
                provider_factory=lambda _: OpenAIResponsesClient(client, observability_disabled=True),
                model=model,
                clock=clock,
            )
        finally:
            await client.close()
    else:
        report = await run_general_evaluation(
            dataset,
            mode="deterministic",
            provider_factory=None,
            model=model,
            clock=clock,
        )

    report["dataset_sha256"] = hashlib.sha256(raw_dataset.replace(b"\r\n", b"\n")).hexdigest()
    report["prompt_sha256"] = hashlib.sha256(GENERAL_CHAT_SYSTEM_INSTRUCTIONS.encode()).hexdigest()
    arguments.output_path.parent.mkdir(parents=True, exist_ok=True)
    arguments.output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    metrics = report["metrics"]
    print(
        f"[general-eval] mode={report['run_mode']} model={model} "
        f"passed={metrics['passed_paths']}/{metrics['total_paths']} "
        f"history={metrics['history_baseline_passed']}->{metrics['history_treatment_passed']}/{metrics['history_case_count']} "
        f"emergency_short_circuit={metrics['emergency_guard_short_circuit_passed']} "
        f"p95={metrics['latency_p95_ms']}ms tokens={metrics['total_tokens']} "
        f"output={arguments.output_path}"
    )
    return 0 if report["passed"] else 1


def _parse_arguments(argv: list[str] | None = None) -> GeneralRunnerArguments:
    parser = argparse.ArgumentParser(description="Run the synthetic non-prescription general Chat evaluation")
    parser.add_argument("--mode", choices=("deterministic", "live"), default="deterministic")
    parser.add_argument("--dataset", type=Path, default=_DEFAULT_DATASET_PATH)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--output", type=Path, required=True)
    parsed = parser.parse_args(argv)
    return GeneralRunnerArguments(
        mode=parsed.mode,
        dataset_path=parsed.dataset,
        output_path=parsed.output,
        model=parsed.model,
    )


def main(argv: list[str] | None = None) -> int:
    try:
        return asyncio.run(execute(_parse_arguments(argv), environment=os.environ))
    except LiveEvaluationConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
