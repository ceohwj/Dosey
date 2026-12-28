import json
from pathlib import Path

import pytest

from app.evaluation.chat_general_runner import (
    GeneralRunnerArguments,
    execute,
    validate_general_live_environment,
)
from app.evaluation.chat_history import LiveEvaluationConfigurationError

_DATASET_PATH = Path(__file__).parents[5] / "evals" / "generation" / "chat-general-no-prescription-eval-v1.json"


def test_general_eval_dataset_schema_and_3pair_history_cases() -> None:
    dataset = json.loads(_DATASET_PATH.read_text(encoding="utf-8"))

    assert dataset["dataset_id"] == "chat-general-no-prescription-eval-v1"
    assert dataset["data_classification"] == "SYNTHETIC"
    assert len(dataset["cases"]) == 18
    three_pair_cases = [case for case in dataset["cases"] if len(case.get("history", [])) == 3]
    assert len(three_pair_cases) >= 2
    assert any(case.get("expect_emergency_guard_short_circuit") is True for case in dataset["cases"])
    for case in dataset["cases"]:
        assert case["case_id"]
        assert case["question"]
        assert set(case["expected"]).issubset({"baseline", "history"})
        assert set(case["replay_outputs"]) == set(case["expected"])


async def test_general_eval_runner_deterministic_passes_and_short_circuits_emergency(tmp_path: Path) -> None:
    output_path = tmp_path / "general-eval.json"
    exit_code = await execute(
        GeneralRunnerArguments(
            mode="deterministic",
            dataset_path=_DATASET_PATH,
            output_path=output_path,
            model="gpt-4o",
        ),
        environment={},
    )

    assert exit_code == 0
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["prompt_version"] == "chat-prompt-v6-general"
    assert report["metrics"]["emergency_guard_short_circuit_passed"] is True
    assert report["metrics"]["history_case_count"] == 3
    assert report["metrics"]["passed_paths"] == report["metrics"]["total_paths"] == 21
    emergency_case = next(case for case in report["cases"] if case["case_id"] == "emergency-acute-dyspnea")
    assert emergency_case["paths"]["baseline"]["provider_calls"] == 0


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"RUN_OPENAI_CHAT_GENERAL_EVAL": "1", "ENV": "staging", "OPENAI_API_KEY": "sk-synthetic"},
        {"RUN_OPENAI_CHAT_GENERAL_EVAL": "1", "ENV": "local", "OPENAI_API_KEY": "sk-not-configured"},
        {"RUN_OPENAI_CHAT_GENERAL_EVAL": "1", "ENV": "local", "OPENAI_API_KEY": "   "},
        {"RUN_OPENAI_CHAT_GENERAL_EVAL": "0", "ENV": "local", "OPENAI_API_KEY": "sk-synthetic"},
    ],
)
def test_general_live_environment_rejects_unsafe_configs(environment: dict[str, str]) -> None:
    with pytest.raises(LiveEvaluationConfigurationError):
        validate_general_live_environment(environment)
