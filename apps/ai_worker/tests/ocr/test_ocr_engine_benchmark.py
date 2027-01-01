"""Unit tests for the shared OCR 4-way comparison scorer."""

from ai_worker.tasks.evaluation.ocr_engine_benchmark import (
    match_medication_rows,
    normalize_date,
    normalize_number,
    normalize_text,
    parse_vlm_json_output,
    raw_tokens_to_fields,
    recognized_fields_to_draft,
    score_prediction,
)
from provider_contracts.ocr import RecognizedField


def test_normalization_rules_match_legacy_comparison() -> None:
    assert normalize_text("아침 · 저녁 식후") == "아침·저녁식후"
    assert normalize_text("아침•저녁식후") == "아침·저녁식후"
    assert normalize_date("2026년 8월 12일") == "2026-08-12"
    assert normalize_date("2026.08.12") == "2026-08-12"
    assert normalize_date("2026/8/2") == "2026-08-02"
    assert normalize_number("1.0") == "1"
    assert normalize_number(2) == "2"
    assert normalize_number(None) is None


def test_recognized_fields_join_medication_name_and_strength() -> None:
    fields = [
        RecognizedField(medication_index=0, field_type="PRESCRIBED_DATE", raw_value="2026-08-12", confidence_score=0.9),
        RecognizedField(
            medication_index=1, field_type="MEDICATION_NAME", raw_value="메트포르민정", confidence_score=0.9
        ),
        RecognizedField(medication_index=1, field_type="MEDICATION_STRENGTH", raw_value="500mg", confidence_score=0.9),
        RecognizedField(medication_index=1, field_type="DOSE_VALUE", raw_value="1", confidence_score=0.9),
        RecognizedField(medication_index=1, field_type="DOSE_UNIT", raw_value="정", confidence_score=0.9),
        RecognizedField(medication_index=1, field_type="FREQUENCY_PER_DAY", raw_value="2", confidence_score=0.9),
        RecognizedField(medication_index=1, field_type="DURATION_DAYS", raw_value="30", confidence_score=0.9),
        RecognizedField(medication_index=1, field_type="TIMING", raw_value="아침·저녁 식후", confidence_score=0.9),
    ]
    draft = recognized_fields_to_draft(fields)
    assert draft["prescribed_date"] == "2026-08-12"
    assert draft["medications"][0]["medication_name"] == "메트포르민정 500mg"


def test_score_prediction_tracks_numeric_mismatch_extra_rows_and_birthdate() -> None:
    expected = {
        "prescribed_date": "2026-08-12",
        "medications": [
            {
                "medication_name": "메트포르민정 500mg",
                "dose_value": "1",
                "dose_unit": "정",
                "frequency_per_day": 2,
                "duration_days": 30,
                "timing": "아침·저녁 식후",
            }
        ],
    }
    predicted = {
        "prescribed_date": "1978-05-03",
        "medications": [
            {
                "medication_name": "메트포르민정 50mg",
                "dose_value": "10",
                "dose_unit": "정",
                "frequency_per_day": 2,
                "duration_days": None,
                "timing": "아침 · 저녁 식후",
            },
            {
                "medication_name": "복약안내문장",
                "dose_value": None,
                "dose_unit": None,
                "frequency_per_day": None,
                "duration_days": None,
                "timing": None,
            },
        ],
    }
    result = score_prediction("prescription_clean", expected, predicted)
    assert result.expected_fields == 7
    assert result.matched_fields == 3
    assert result.missing_or_mismatched_fields == 4
    assert result.false_positive_fields == 4
    assert result.extra_medication_rows == 1
    assert result.numeric_mismatch_count == 2
    assert result.birthdate_as_prescribed_date == 1
    assert result.prescribed_date_wrong_value == 1


def test_match_medication_rows_handles_missing_middle_row() -> None:
    expected = [
        {"medication_name": "A정 10mg", "dose_value": "1"},
        {"medication_name": "B정 20mg", "dose_value": "1"},
        {"medication_name": "C정 30mg", "dose_value": "1"},
    ]
    actual = [
        {"medication_name": "A정 10mg", "dose_value": "1"},
        {"medication_name": "C정 30mg", "dose_value": "1"},
    ]
    assert match_medication_rows(expected, actual) == [(0, 0), (2, 1)]


def test_raw_tokens_to_fields_accepts_polygon_and_xyxy() -> None:
    fields = raw_tokens_to_fields(
        [
            {"text": "메트포르민정", "confidence": 0.95, "bbox": [[10, 20], [110, 20], [110, 40], [10, 40]]},
            {"text": "500mg", "confidence": None, "bbox": [120, 20, 180, 40]},
        ]
    )
    assert len(fields) == 2
    assert fields[0].center_x == 60.0
    assert fields[0].center_y == 30.0
    assert fields[0].width == 100.0
    assert fields[0].height == 20.0
    assert fields[1].center_x == 150.0


def test_parse_vlm_json_output_strips_code_fence() -> None:
    draft, error = parse_vlm_json_output(
        '```json\n{"prescribed_date":"2026-08-12","medications":[{"medication_name":"테스트정 10mg"}]}\n```'
    )
    assert error is None
    assert draft is not None
    assert draft["prescribed_date"] == "2026-08-12"
    assert len(draft["medications"]) == 1
