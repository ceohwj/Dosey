"""Zero-shot benchmark and shared scorer for OCR engine comparison (Phase A)."""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import os
import re
import sys
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from ocr_runtime.prescription_ocr_structurer import PrescriptionOcrStructurer
from provider_contracts.ocr import RawRecognizedField, RecognizedField

BASELINE_IMAGE_STEMS: tuple[str, ...] = (
    "prescription_clean",
    "prescription_long_name",
    "prescription_multi_medications",
    "prescription_skewed",
    "prescription_damaged",
)
FORMAT_IMAGE_STEMS: tuple[str, ...] = ("prescription_clean_jpg",)
ALL_IMAGE_STEMS: tuple[str, ...] = BASELINE_IMAGE_STEMS + FORMAT_IMAGE_STEMS

MEDICATION_FIELDS: tuple[str, ...] = (
    "medication_name",
    "dose_value",
    "dose_unit",
    "frequency_per_day",
    "duration_days",
    "timing",
)
NUMERIC_MEDICATION_FIELDS: frozenset[str] = frozenset({"dose_value", "frequency_per_day", "duration_days"})

_STRENGTH_TOKEN_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|mL|iu|IU|%)")
_DATE_PATTERN = re.compile(r"(?P<year>\d{4})\D+(?P<month>\d{1,2})\D+(?P<day>\d{1,2})(?!\d)")
_NUMBER_PATTERN = re.compile(r"^\d+(?:\.\d+)?$")
_MIDDLE_DOT_TRANSLATION = str.maketrans({"ㆍ": "·", "•": "·", "‧": "·", "・": "·"})
_CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

# Fixed zero-shot prompt shared verbatim by Qwen2.5-VL-3B-Instruct (MLX) and GPT Vision.
VLM_OCR_SYSTEM_PROMPT = """
당신은 한국어 처방전 이미지에서 복약 정보만 JSON으로 추출하는 도구입니다.

원칙:
1. 이미지에 실제로 보이는 문자만 추출하고, 보이지 않거나 판독 불가한 값은 null로 반환하세요.
2. 환자명, 병원명, 의사명, 주소, 전화번호, 주민등록번호, 생년월일은 절대 출력하지 마세요.
3. prescribed_date는 교부일자(없으면 발행일자 또는 처방일자)만 YYYY-MM-DD 형식으로 반환하세요. 생년월일이나 라벨이 불분명한 날짜는 넣지 마세요.
4. 약품 표 아래의 복약 안내 문장, 주의사항, 조제 내역 문장은 약품 행(medications)에 절대 넣지 마세요.
5. medications는 위에서 아래 순서대로 반환하세요.
6. medication_name에는 이미지에 적힌 약품명과 함량(예: 500mg, 10mg)을 함께 넣으세요.
7. dose_value(1회 투여량 숫자 문자열), dose_unit(정·캡슐·포·mL 등), frequency_per_day(1일 투여 횟수 정수), duration_days(총 투약일수 정수), timing(복용 시점 문자열)을 분리하세요.
8. 설명 문장이나 마크다운 없이 오직 아래 스키마의 JSON 객체 하나만 출력하세요.

출력 스키마:
{
  "prescribed_date": "YYYY-MM-DD 또는 null",
  "medications": [
    {
      "medication_name": "문자열",
      "dose_value": "문자열 또는 null",
      "dose_unit": "문자열 또는 null",
      "frequency_per_day": 정수 또는 null,
      "duration_days": 정수 또는 null,
      "timing": "문자열 또는 null"
    }
  ]
}
""".strip()

# USD per 1M tokens (OpenAI public standard API rates as baseline estimate).
GPT_VISION_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
}


@dataclass(frozen=True)
class ImageScore:
    stem: str
    expected_fields: int
    matched_fields: int
    missing_or_mismatched_fields: int
    false_positive_fields: int
    recall_percent: float
    precision_percent: float | None
    expected_medication_rows: int
    actual_medication_rows: int
    exact_medication_rows: int
    medication_row_exact_rate_percent: float
    extra_medication_rows: int
    numeric_mismatch_count: int
    birthdate_as_prescribed_date: int
    prescribed_date_wrong_value: int
    field_diffs: list[dict[str, Any]]
    structure_error: str | None = None


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", str(value)).translate(_MIDDLE_DOT_TRANSLATION).strip()
    if not text or text.lower() == "null":
        return None
    return re.sub(r"\s+", "", text)


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if not text or text.lower() == "null":
        return None
    match = _DATE_PATTERN.search(text)
    if match is None:
        return normalize_text(text)
    year = int(match.group("year"))
    month = int(match.group("month"))
    day = int(match.group("day"))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return normalize_text(text)
    return f"{year:04d}-{month:02d}-{day:02d}"


def normalize_number(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = unicodedata.normalize("NFKC", str(value)).strip()
    if not text or text.lower() == "null":
        return None
    if _NUMBER_PATTERN.fullmatch(text):
        number = float(text)
        if number.is_integer():
            return str(int(number))
        return f"{number:g}"
    return re.sub(r"\s+", "", text)


def normalize_field(field_name: str, value: Any) -> str | None:
    if field_name == "prescribed_date":
        return normalize_date(value)
    if field_name in NUMERIC_MEDICATION_FIELDS:
        return normalize_number(value)
    return normalize_text(value)


def _extract_strength_tokens(name: str | None) -> list[str]:
    if not name:
        return []
    return [f"{normalize_number(m.group(1))}{m.group(2).lower()}" for m in _STRENGTH_TOKEN_PATTERN.finditer(name)]


def _pair_score(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> tuple[int, float]:
    exact_matches = 0
    for field_name in MEDICATION_FIELDS:
        exp_val = normalize_field(field_name, expected.get(field_name))
        act_val = normalize_field(field_name, actual.get(field_name))
        if exp_val is not None and act_val is not None and exp_val == act_val:
            exact_matches += 1
    exp_name = normalize_text(expected.get("medication_name")) or ""
    act_name = normalize_text(actual.get("medication_name")) or ""
    similarity = SequenceMatcher(None, exp_name, act_name).ratio() if exp_name and act_name else 0.0
    return exact_matches, similarity


def _greedy_match_rows(weights: Sequence[Sequence[tuple[int, float]]]) -> list[tuple[int, int]]:
    candidates = [
        (weights[i][j][0], weights[i][j][1], i, j)
        for i in range(len(weights))
        for j in range(len(weights[i]))
        if weights[i][j][0] > 0 or weights[i][j][1] >= 0.25
    ]
    candidates.sort(key=lambda item: (-item[0], -item[1], item[2], item[3]))
    matched_exp: set[int] = set()
    matched_act: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, _, exp_idx, act_idx in candidates:
        if exp_idx in matched_exp or act_idx in matched_act:
            continue
        matched_exp.add(exp_idx)
        matched_act.add(act_idx)
        pairs.append((exp_idx, act_idx))
    pairs.sort()
    return pairs


def match_medication_rows(
    expected_rows: Sequence[Mapping[str, Any]],
    actual_rows: Sequence[Mapping[str, Any]],
) -> list[tuple[int, int]]:
    """Return optimal 1:1 (expected_idx, actual_idx) pairs maximizing matches then name similarity."""
    num_exp = len(expected_rows)
    num_act = len(actual_rows)
    if num_exp == 0 or num_act == 0:
        return []

    weights = [[_pair_score(expected_rows[i], actual_rows[j]) for j in range(num_act)] for i in range(num_exp)]
    if num_exp > 8 or num_act > 10:
        return _greedy_match_rows(weights)

    best_score = (-1, -1.0)
    best_pairs: list[tuple[int, int]] = []
    used_actual: set[int] = set()
    current_pairs: list[tuple[int, int]] = []

    def dfs(exp_idx: int, total_exact: int, total_sim: float) -> None:
        nonlocal best_score, best_pairs
        if exp_idx == num_exp:
            candidate = (total_exact, round(total_sim, 6))
            if candidate > best_score:
                best_score = candidate
                best_pairs = list(current_pairs)
            return
        for act_idx in range(num_act):
            if act_idx in used_actual:
                continue
            exact_count, sim = weights[exp_idx][act_idx]
            if exact_count == 0 and sim < 0.25:
                continue
            used_actual.add(act_idx)
            current_pairs.append((exp_idx, act_idx))
            dfs(exp_idx + 1, total_exact + exact_count, total_sim + sim)
            current_pairs.pop()
            used_actual.remove(act_idx)
        dfs(exp_idx + 1, total_exact, total_sim)

    dfs(0, 0, 0.0)
    return best_pairs


def _is_birthdate_like(date_str: str | None) -> bool:
    if not date_str:
        return False
    match = _DATE_PATTERN.search(date_str)
    if match is None:
        return False
    return int(match.group("year")) < 2000


def _is_numeric_field_mismatch(field_name: str, exp_val: str | None, act_val: str | None) -> bool:
    if field_name in NUMERIC_MEDICATION_FIELDS:
        return True
    if field_name == "medication_name":
        exp_strength = _extract_strength_tokens(exp_val)
        act_strength = _extract_strength_tokens(act_val)
        return bool(exp_strength and act_strength and exp_strength != act_strength)
    return False


def _score_row_fields(
    row_number: int,
    exp_row: Mapping[str, Any],
    act_row: Mapping[str, Any],
) -> tuple[int, int, int, int, bool, list[dict[str, Any]]]:
    matched = 0
    missing = 0
    false_pos = 0
    numeric_err = 0
    all_match = True
    diffs: list[dict[str, Any]] = []
    for field_name in MEDICATION_FIELDS:
        exp_val = normalize_field(field_name, exp_row.get(field_name))
        act_val = normalize_field(field_name, act_row.get(field_name))
        if exp_val is not None and act_val is not None and exp_val == act_val:
            matched += 1
            continue
        all_match = False
        missing += 1
        if act_val is not None:
            false_pos += 1
            if _is_numeric_field_mismatch(field_name, exp_val, act_val):
                numeric_err += 1
        diffs.append({"row": row_number, "field": field_name, "expected": exp_val, "actual": act_val})
    return matched, missing, false_pos, numeric_err, all_match, diffs


def score_prediction(
    stem: str,
    expected: Mapping[str, Any],
    predicted: Mapping[str, Any] | None,
    *,
    structure_error: str | None = None,
) -> ImageScore:
    exp_meds: list[Mapping[str, Any]] = list(expected.get("medications", []))
    act_meds: list[Mapping[str, Any]] = list(predicted.get("medications", [])) if predicted else []
    expected_fields = 1 + len(exp_meds) * len(MEDICATION_FIELDS)
    matched_fields = 0
    missing_or_mismatched = 0
    false_positives = 0
    numeric_mismatches = 0
    birthdate_as_prescribed = 0
    prescribed_date_wrong = 0
    diffs: list[dict[str, Any]] = []

    exp_date = normalize_field("prescribed_date", expected.get("prescribed_date"))
    act_date = normalize_field("prescribed_date", predicted.get("prescribed_date")) if predicted else None
    if act_date is not None and exp_date is not None and act_date == exp_date:
        matched_fields += 1
    else:
        missing_or_mismatched += 1
        if act_date is not None:
            false_positives += 1
            prescribed_date_wrong += 1
            if _is_birthdate_like(act_date):
                birthdate_as_prescribed += 1
        diffs.append({"row": 0, "field": "prescribed_date", "expected": exp_date, "actual": act_date})

    pairs = match_medication_rows(exp_meds, act_meds)
    pair_map = dict(pairs)
    matched_actual_indices = {act_idx for _, act_idx in pairs}
    exact_rows = 0

    for exp_idx, exp_row in enumerate(exp_meds):
        act_idx = pair_map.get(exp_idx)
        act_row = act_meds[act_idx] if act_idx is not None else {}
        m, mis, fp, num_err, row_ok, row_diffs = _score_row_fields(exp_idx + 1, exp_row, act_row)
        matched_fields += m
        missing_or_mismatched += mis
        false_positives += fp
        numeric_mismatches += num_err
        diffs.extend(row_diffs)
        exact_rows += int(row_ok)

    for act_idx, act_row in enumerate(act_meds):
        if act_idx in matched_actual_indices:
            continue
        for field_name in MEDICATION_FIELDS:
            act_val = normalize_field(field_name, act_row.get(field_name))
            if act_val is not None:
                false_positives += 1
                diffs.append({"row": f"extra-{act_idx + 1}", "field": field_name, "expected": None, "actual": act_val})

    recall = round((matched_fields / expected_fields) * 100.0, 1) if expected_fields else 0.0
    precision_denom = matched_fields + false_positives
    precision = round((matched_fields / precision_denom) * 100.0, 1) if precision_denom else None
    row_exact_rate = round((exact_rows / len(exp_meds)) * 100.0, 1) if exp_meds else 0.0

    return ImageScore(
        stem=stem,
        expected_fields=expected_fields,
        matched_fields=matched_fields,
        missing_or_mismatched_fields=missing_or_mismatched,
        false_positive_fields=false_positives,
        recall_percent=recall,
        precision_percent=precision,
        expected_medication_rows=len(exp_meds),
        actual_medication_rows=len(act_meds),
        exact_medication_rows=exact_rows,
        medication_row_exact_rate_percent=row_exact_rate,
        extra_medication_rows=max(0, len(act_meds) - len(exp_meds)),
        numeric_mismatch_count=numeric_mismatches,
        birthdate_as_prescribed_date=birthdate_as_prescribed,
        prescribed_date_wrong_value=prescribed_date_wrong,
        field_diffs=diffs,
        structure_error=structure_error,
    )


def raw_tokens_to_fields(raw_tokens: Sequence[Mapping[str, Any]]) -> list[RawRecognizedField]:
    """Convert polygon/bbox OCR tokens into canonical RawRecognizedField objects."""
    fields: list[RawRecognizedField] = []
    for token in raw_tokens:
        text = str(token.get("text", "")).strip()
        if not text:
            continue
        conf_raw = token.get("confidence")
        confidence = float(conf_raw) if isinstance(conf_raw, (int, float)) else None
        bbox = token.get("bbox")
        if not isinstance(bbox, list) or not bbox:
            continue
        if isinstance(bbox[0], (list, tuple)) and len(bbox[0]) >= 2:
            xs = [float(point[0]) for point in bbox]
            ys = [float(point[1]) for point in bbox]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
        elif len(bbox) == 4 and all(isinstance(v, (int, float)) for v in bbox):
            min_x, min_y, max_x, max_y = (float(v) for v in bbox)
        else:
            continue
        width = max(0.0, max_x - min_x)
        height = max(1.0, max_y - min_y)
        fields.append(
            RawRecognizedField(
                raw_value=text,
                confidence_score=confidence,
                center_x=(min_x + max_x) / 2.0,
                center_y=(min_y + max_y) / 2.0,
                height=height,
                width=width,
            )
        )
    return fields


def recognized_fields_to_draft(fields: Sequence[RecognizedField]) -> dict[str, Any]:
    """Convert PrescriptionOcrStructurer output into expected/*.expected.json shape.

    MEDICATION_NAME and MEDICATION_STRENGTH are joined with a space so coordinate OCR
    engines are evaluated fairly against expected medication strings (e.g. '메트포르민정 500mg').
    """
    prescribed_date: str | None = None
    grouped: dict[int, dict[str, str | None]] = {}
    for item in fields:
        if item.medication_index == 0 and item.field_type == "PRESCRIBED_DATE":
            prescribed_date = item.normalized_value or item.raw_value
            continue
        if item.medication_index <= 0:
            continue
        bucket = grouped.setdefault(item.medication_index, {})
        value = item.normalized_value if item.normalized_value is not None else item.raw_value
        bucket[item.field_type] = value

    medications: list[dict[str, Any]] = []
    for index in sorted(grouped):
        bucket = grouped[index]
        name = (bucket.get("MEDICATION_NAME") or "").strip()
        strength = (bucket.get("MEDICATION_STRENGTH") or "").strip()
        combined_name = f"{name} {strength}".strip() if (name or strength) else None
        medications.append(
            {
                "medication_name": combined_name,
                "dose_value": bucket.get("DOSE_VALUE"),
                "dose_unit": bucket.get("DOSE_UNIT"),
                "frequency_per_day": bucket.get("FREQUENCY_PER_DAY"),
                "duration_days": bucket.get("DURATION_DAYS"),
                "timing": bucket.get("TIMING"),
            }
        )
    return {
        "prescribed_date": prescribed_date,
        "medications": medications,
    }


def parse_vlm_json_output(raw_text: str) -> tuple[dict[str, Any] | None, str | None]:
    cleaned = _CODE_FENCE_PATTERN.sub("", raw_text.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None, "NO_JSON_OBJECT"
    snippet = cleaned[start : end + 1]
    try:
        parsed = json.loads(snippet)
    except json.JSONDecodeError as exc:
        return None, f"JSON_DECODE_ERROR:{exc.msg}"
    if not isinstance(parsed, dict):
        return None, "TOP_LEVEL_NOT_OBJECT"
    meds = parsed.get("medications")
    if meds is None:
        meds = []
    if not isinstance(meds, list):
        return None, "MEDICATIONS_NOT_LIST"
    normalized_meds: list[dict[str, Any]] = []
    for item in meds:
        if not isinstance(item, dict):
            continue
        normalized_meds.append(
            {
                "medication_name": item.get("medication_name"),
                "dose_value": item.get("dose_value"),
                "dose_unit": item.get("dose_unit"),
                "frequency_per_day": item.get("frequency_per_day"),
                "duration_days": item.get("duration_days"),
                "timing": item.get("timing"),
            }
        )
    return {
        "prescribed_date": parsed.get("prescribed_date"),
        "medications": normalized_meds,
    }, None


def _percentile_ms(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * quantile) - 1)
    return round(ordered[index], 1)


def _aggregate_scores(scores: Sequence[ImageScore]) -> dict[str, Any]:
    expected_fields = sum(s.expected_fields for s in scores)
    matched_fields = sum(s.matched_fields for s in scores)
    missing_or_mismatched = sum(s.missing_or_mismatched_fields for s in scores)
    false_positives = sum(s.false_positive_fields for s in scores)
    expected_rows = sum(s.expected_medication_rows for s in scores)
    exact_rows = sum(s.exact_medication_rows for s in scores)
    precision_denom = matched_fields + false_positives
    return {
        "expected_fields": expected_fields,
        "matched_fields": matched_fields,
        "missing_or_mismatched_fields": missing_or_mismatched,
        "false_positive_fields": false_positives,
        "recall_percent": round((matched_fields / expected_fields) * 100.0, 1) if expected_fields else 0.0,
        "precision_percent": round((matched_fields / precision_denom) * 100.0, 1) if precision_denom else None,
        "expected_medication_rows": expected_rows,
        "exact_medication_rows": exact_rows,
        "medication_row_exact_rate_percent": round((exact_rows / expected_rows) * 100.0, 1) if expected_rows else 0.0,
        "extra_medication_rows": sum(s.extra_medication_rows for s in scores),
        "numeric_mismatch_count": sum(s.numeric_mismatch_count for s in scores),
        "birthdate_as_prescribed_date": sum(s.birthdate_as_prescribed_date for s in scores),
        "prescribed_date_wrong_value": sum(s.prescribed_date_wrong_value for s in scores),
    }


def _score_to_dict(score: ImageScore) -> dict[str, Any]:
    return {
        "stem": score.stem,
        "expected_fields": score.expected_fields,
        "matched_fields": score.matched_fields,
        "missing_or_mismatched_fields": score.missing_or_mismatched_fields,
        "false_positive_fields": score.false_positive_fields,
        "recall_percent": score.recall_percent,
        "precision_percent": score.precision_percent,
        "expected_medication_rows": score.expected_medication_rows,
        "actual_medication_rows": score.actual_medication_rows,
        "exact_medication_rows": score.exact_medication_rows,
        "medication_row_exact_rate_percent": score.medication_row_exact_rate_percent,
        "extra_medication_rows": score.extra_medication_rows,
        "numeric_mismatch_count": score.numeric_mismatch_count,
        "birthdate_as_prescribed_date": score.birthdate_as_prescribed_date,
        "prescribed_date_wrong_value": score.prescribed_date_wrong_value,
        "structure_error": score.structure_error,
        "field_diffs": score.field_diffs,
    }


def _load_expected_cases(fixture_dir: Path) -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {}
    for stem in ALL_IMAGE_STEMS:
        path = fixture_dir / "expected" / f"{stem}.expected.json"
        cases[stem] = json.loads(path.read_text(encoding="utf-8"))
    return cases


def _build_report(
    *,
    engine_id: str,
    display_name: str,
    execution_mode: str,
    model_info: dict[str, Any],
    coordinates_supported: bool,
    external_transfer: bool,
    scores: Sequence[ImageScore],
    per_image_meta: Mapping[str, dict[str, Any]],
    cold_start_ms: float | None,
    peak_rss_mb: float | None,
    disk_size_mb: float | None,
    total_input_tokens: int = 0,
    total_output_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
) -> dict[str, Any]:
    baseline_scores = [s for s in scores if s.stem in BASELINE_IMAGE_STEMS]
    format_scores = [s for s in scores if s.stem in FORMAT_IMAGE_STEMS]
    latencies = [
        float(per_image_meta[s.stem]["latency_ms"])
        for s in scores
        if per_image_meta.get(s.stem, {}).get("latency_ms") is not None
    ]
    images_dict: dict[str, Any] = {}
    for score in scores:
        entry = _score_to_dict(score)
        entry.update(per_image_meta.get(score.stem, {}))
        images_dict[score.stem] = entry
    return {
        "engine_id": engine_id,
        "display_name": display_name,
        "execution_mode": execution_mode,
        "coordinates_supported": coordinates_supported,
        "external_transfer": external_transfer,
        "model_info": model_info,
        "baseline_total": _aggregate_scores(baseline_scores),
        "all_6_total": _aggregate_scores(scores),
        "format_jpg": _aggregate_scores(format_scores) if format_scores else None,
        "performance": {
            "cold_start_ms": cold_start_ms,
            "latency_p50_ms": _percentile_ms(latencies, 0.50),
            "latency_p95_ms": _percentile_ms(latencies, 0.95),
            "latency_mean_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
            "peak_rss_mb": peak_rss_mb,
            "disk_size_mb": disk_size_mb,
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "estimated_cost_usd": round(estimated_cost_usd, 6),
            "estimated_cost_per_image_usd": round(estimated_cost_usd / len(scores), 6) if scores else 0.0,
        },
        "images": images_dict,
    }


def _cmd_score_raw(args: argparse.Namespace) -> int:
    fixture_dir: Path = args.fixture_dir
    raw_payload = json.loads(args.input.read_text(encoding="utf-8"))
    expected_cases = _load_expected_cases(fixture_dir)
    structurer = PrescriptionOcrStructurer()
    scores: list[ImageScore] = []
    per_image_meta: dict[str, dict[str, Any]] = {}

    for stem in ALL_IMAGE_STEMS:
        item = raw_payload["images"].get(stem, {})
        raw_tokens = item.get("raw_tokens", [])
        raw_fields = raw_tokens_to_fields(raw_tokens)
        error: str | None = item.get("error")
        predicted: dict[str, Any] | None = None
        struct_ms = 0.0
        if error is None:
            started = time.perf_counter()
            structured = structurer.structure(raw_fields)
            struct_ms = (time.perf_counter() - started) * 1000.0
            predicted = recognized_fields_to_draft(structured)
        scores.append(score_prediction(stem, expected_cases[stem], predicted, structure_error=error))
        ocr_ms = float(item.get("ocr_ms", 0.0))
        per_image_meta[stem] = {
            "raw_token_count": len(raw_fields),
            "ocr_ms": round(ocr_ms, 1),
            "structure_ms": round(struct_ms, 1),
            "latency_ms": round(ocr_ms + struct_ms, 1),
            "predicted": predicted,
        }

    report = _build_report(
        engine_id=raw_payload["engine_id"],
        display_name=raw_payload["display_name"],
        execution_mode="LOCAL_COORDINATE_OCR_WITH_CANONICAL_STRUCTURER",
        model_info=raw_payload.get("model_info", {}),
        coordinates_supported=True,
        external_transfer=False,
        scores=scores,
        per_image_meta=per_image_meta,
        cold_start_ms=raw_payload.get("cold_start_ms"),
        peak_rss_mb=raw_payload.get("peak_rss_mb"),
        disk_size_mb=raw_payload.get("disk_size_mb"),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bt = report["baseline_total"]
    print(
        f"[ocr-bench] engine={report['engine_id']} recall={bt['recall_percent']}% "
        f"precision={bt['precision_percent']}% row_exact={bt['medication_row_exact_rate_percent']}% "
        f"num_err={bt['numeric_mismatch_count']} extra_rows={bt['extra_medication_rows']} "
        f"p50={report['performance']['latency_p50_ms']}ms out={args.output}"
    )
    return 0


def _cmd_score_vlm(args: argparse.Namespace) -> int:
    fixture_dir: Path = args.fixture_dir
    raw_payload = json.loads(args.input.read_text(encoding="utf-8"))
    expected_cases = _load_expected_cases(fixture_dir)
    scores: list[ImageScore] = []
    per_image_meta: dict[str, dict[str, Any]] = {}

    for stem in ALL_IMAGE_STEMS:
        item = raw_payload["images"].get(stem, {})
        error: str | None = item.get("error")
        predicted: dict[str, Any] | None = None
        if error is None:
            raw_text = item.get("raw_text", "")
            predicted, error = parse_vlm_json_output(raw_text)
        scores.append(score_prediction(stem, expected_cases[stem], predicted, structure_error=error))
        per_image_meta[stem] = {
            "latency_ms": round(float(item.get("latency_ms", 0.0)), 1),
            "predicted": predicted,
            "resized_to": item.get("resized_to"),
        }

    report = _build_report(
        engine_id=raw_payload["engine_id"],
        display_name=raw_payload["display_name"],
        execution_mode="LOCAL_VLM_ZERO_SHOT_JSON",
        model_info=raw_payload.get("model_info", {}),
        coordinates_supported=False,
        external_transfer=False,
        scores=scores,
        per_image_meta=per_image_meta,
        cold_start_ms=raw_payload.get("cold_start_ms"),
        peak_rss_mb=raw_payload.get("peak_rss_mb"),
        disk_size_mb=raw_payload.get("disk_size_mb"),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bt = report["baseline_total"]
    print(
        f"[ocr-bench] engine={report['engine_id']} recall={bt['recall_percent']}% "
        f"precision={bt['precision_percent']}% row_exact={bt['medication_row_exact_rate_percent']}% "
        f"num_err={bt['numeric_mismatch_count']} extra_rows={bt['extra_medication_rows']} "
        f"p50={report['performance']['latency_p50_ms']}ms out={args.output}"
    )
    return 0


def _cmd_run_gpt_vision(args: argparse.Namespace) -> int:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        print("OPENAI_API_KEY is not set", file=sys.stderr)
        return 2
    from openai import OpenAI

    model: str = args.model
    engine_id = model.replace("-", "_")
    fixture_dir: Path = args.fixture_dir
    expected_cases = _load_expected_cases(fixture_dir)
    client = OpenAI(api_key=api_key, timeout=60.0)
    in_price, out_price = GPT_VISION_PRICING_PER_1M.get(model, (0.0, 0.0))

    scores: list[ImageScore] = []
    per_image_meta: dict[str, dict[str, Any]] = {}
    total_in = 0
    total_out = 0
    total_cost = 0.0
    resolved_model = model

    for stem in ALL_IMAGE_STEMS:
        expected = expected_cases[stem]
        image_path = fixture_dir / "images" / expected["image"]
        mime = "image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        started = time.perf_counter()
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": VLM_OCR_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "이 처방전 이미지의 복약 정보를 JSON으로 추출하세요."},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": "high"}},
                    ],
                },
            ],
        )
        latency_ms = (time.perf_counter() - started) * 1000.0
        resolved_model = response.model or model
        raw_text = response.choices[0].message.content or ""
        usage = response.usage
        in_tok = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
        out_tok = int(usage.completion_tokens) if usage and usage.completion_tokens else 0
        total_in += in_tok
        total_out += out_tok
        total_cost += (in_tok / 1_000_000.0) * in_price + (out_tok / 1_000_000.0) * out_price
        predicted, error = parse_vlm_json_output(raw_text)
        scores.append(score_prediction(stem, expected, predicted, structure_error=error))
        per_image_meta[stem] = {
            "latency_ms": round(latency_ms, 1),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "predicted": predicted,
        }

    report = _build_report(
        engine_id=engine_id,
        display_name=f"GPT Vision ({model})",
        execution_mode="REMOTE_VLM_ZERO_SHOT_JSON",
        model_info={"requested_model": model, "resolved_model": resolved_model, "detail": "high"},
        coordinates_supported=False,
        external_transfer=True,
        scores=scores,
        per_image_meta=per_image_meta,
        cold_start_ms=0.0,
        peak_rss_mb=None,
        disk_size_mb=0.0,
        total_input_tokens=total_in,
        total_output_tokens=total_out,
        estimated_cost_usd=total_cost,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bt = report["baseline_total"]
    print(
        f"[ocr-bench] engine={engine_id} model={resolved_model} recall={bt['recall_percent']}% "
        f"precision={bt['precision_percent']}% row_exact={bt['medication_row_exact_rate_percent']}% "
        f"num_err={bt['numeric_mismatch_count']} extra_rows={bt['extra_medication_rows']} "
        f"p50={report['performance']['latency_p50_ms']}ms cost=${total_cost:.5f} out={args.output}"
    )
    return 0


def _cmd_summarize(args: argparse.Namespace) -> int:
    results_dir: Path = args.results_dir
    rows: list[dict[str, Any]] = []
    engine_reports: list[dict[str, Any]] = []

    if args.baseline.exists():
        legacy = json.loads(args.baseline.read_text(encoding="utf-8"))
        for key, label in (
            ("clova", "CLOVA OCR (기존 기준선)"),
            ("paddle", "PaddleOCR v5 server_det (기존 기준선)"),
            ("rapid", "RapidOCR 구평가 스크립트 (기존 기준선)"),
        ):
            entry = legacy.get("engines", {}).get(key)
            if not entry:
                continue
            bt = entry["baseline_total"]
            jpg = entry.get("images", {}).get("prescription_clean_jpg", {})
            rows.append(
                {
                    "engine_id": f"legacy_{key}",
                    "display_name": label,
                    "source": "legacy_baseline",
                    "recall_percent": bt["recall_percent"],
                    "precision_percent": bt["precision_percent"],
                    "row_exact_rate_percent": bt["medication_row_exact_rate_percent"],
                    "matched_fields": bt["matched_fields"],
                    "expected_fields": bt["expected_fields"],
                    "false_positive_fields": bt["false_positive_fields"],
                    "jpg_recall_percent": jpg.get("recall_percent"),
                    "numeric_mismatch_count": "N/A",
                    "extra_medication_rows": "N/A",
                    "birthdate_as_prescribed_date": "N/A",
                    "latency_p50_ms": "N/A",
                    "latency_p95_ms": "N/A",
                    "cold_start_ms": "N/A",
                    "peak_rss_mb": "N/A",
                    "disk_size_mb": "N/A",
                    "cost_per_image_usd": "N/A",
                    "coordinates_supported": True,
                    "external_transfer": key == "clova",
                }
            )

    for json_path in sorted(results_dir.glob("*.json")):
        if json_path.name == "summary.json":
            continue
        data = json.loads(json_path.read_text(encoding="utf-8"))
        if "baseline_total" not in data or "performance" not in data:
            continue
        engine_reports.append(data)
        bt = data["baseline_total"]
        jpg = data.get("format_jpg") or {}
        perf = data["performance"]
        rows.append(
            {
                "engine_id": data["engine_id"],
                "display_name": data["display_name"],
                "source": "phase_a_measured",
                "recall_percent": bt["recall_percent"],
                "precision_percent": bt["precision_percent"],
                "row_exact_rate_percent": bt["medication_row_exact_rate_percent"],
                "matched_fields": bt["matched_fields"],
                "expected_fields": bt["expected_fields"],
                "false_positive_fields": bt["false_positive_fields"],
                "jpg_recall_percent": jpg.get("recall_percent"),
                "numeric_mismatch_count": bt["numeric_mismatch_count"],
                "extra_medication_rows": bt["extra_medication_rows"],
                "birthdate_as_prescribed_date": bt["birthdate_as_prescribed_date"],
                "latency_p50_ms": perf["latency_p50_ms"],
                "latency_p95_ms": perf["latency_p95_ms"],
                "cold_start_ms": perf["cold_start_ms"],
                "peak_rss_mb": perf["peak_rss_mb"],
                "disk_size_mb": perf["disk_size_mb"],
                "cost_per_image_usd": perf["estimated_cost_per_image_usd"],
                "coordinates_supported": data["coordinates_supported"],
                "external_transfer": data["external_transfer"],
            }
        )

    summary = {"rows": rows, "measured_engines": [r["engine_id"] for r in engine_reports]}
    summary_json = results_dir / "summary.json"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary_csv = results_dir / "summary.csv"
    if rows:
        with summary_csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    print(f"[ocr-bench] summarized {len(rows)} rows -> {summary_json}, {summary_csv}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Shared OCR 4-way comparison benchmark harness")
    sub = parser.add_subparsers(dest="command", required=True)

    default_fixtures = Path("tests/fixtures/ocr/evaluation")
    default_baseline = Path("tests/evals/ocr/ocr_metrics.json")

    p_raw = sub.add_parser("score-raw")
    p_raw.add_argument("--input", type=Path, required=True)
    p_raw.add_argument("--output", type=Path, required=True)
    p_raw.add_argument("--fixture-dir", type=Path, default=default_fixtures)
    p_raw.set_defaults(func=_cmd_score_raw)

    p_vlm = sub.add_parser("score-vlm")
    p_vlm.add_argument("--input", type=Path, required=True)
    p_vlm.add_argument("--output", type=Path, required=True)
    p_vlm.add_argument("--fixture-dir", type=Path, default=default_fixtures)
    p_vlm.set_defaults(func=_cmd_score_vlm)

    p_gpt = sub.add_parser("run-gpt-vision")
    p_gpt.add_argument("--model", required=True, choices=("gpt-4o", "gpt-4o-mini"))
    p_gpt.add_argument("--output", type=Path, required=True)
    p_gpt.add_argument("--fixture-dir", type=Path, default=default_fixtures)
    p_gpt.set_defaults(func=_cmd_run_gpt_vision)

    p_sum = sub.add_parser("summarize")
    p_sum.add_argument("--results-dir", type=Path, required=True)
    p_sum.add_argument("--baseline", type=Path, default=default_baseline)
    p_sum.set_defaults(func=_cmd_summarize)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
