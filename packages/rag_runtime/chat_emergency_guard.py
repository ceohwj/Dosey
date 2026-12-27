"""Pure pre-retrieval acute emergency symptom guard for medication Chat.

Zero imports from `app` or `ai_worker` so Backend and evaluation layers can
reuse the exact same deterministic triage boundary.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

EMERGENCY_GUARD_MODEL_NAME = "emergency-guard-v1"
EMERGENCY_GUARD_PROMPT_VERSION = "emergency-guard-v1"

_WHITESPACE_RE = re.compile(r"\s+")

_ANAPHYLAXIS_DIRECT_RE = re.compile(
    r"(?:아나필락시스|기도가\s*막히|목구멍이\s*(?:심하게\s*)?붓|혀가\s*(?:심하게\s*)?붓)"
)
_SWELLING_FACE_RE = re.compile(r"(?:입술|눈꺼풀|얼굴|목구멍|혀).{0,20}(?:붓|부어|부풀)")
_AIRWAY_DISTRESS_RE = re.compile(r"(?:숨\s*쉬기\s*힘들|숨을\s*못\s*쉬|숨이\s*안\s*쉬어|호흡\s*곤란|쌕쌕|천명)")
_ACUTE_CUE_RE = re.compile(r"(?:갑자기|방금|지금|당장|심하게|극심|쓰러질|실신)")

_CHEST_SEVERE_RE = re.compile(r"(?:가슴|흉부).{0,15}(?:쥐어짜|짓누르|찢어지|터질\s*듯)")
_CHEST_PAIN_RE = re.compile(r"(?:가슴\s*(?:통증|이\s*아프)|흉통)")
_CHEST_RED_FLAG_RE = re.compile(r"(?:식은땀|왼쪽\s*팔|왼팔|턱\s*통증|어깨.{0,6}저리|20분|실신|쓰러)")

_HEMATEMESIS_RE = re.compile(r"(?:피를\s*토하|피를\s*토했|피를\s*토하면|토혈|객혈)")
_MELENA_RE = re.compile(r"(?:검은|까만|타르).{0,12}(?:변|대변|설사)")
_SHOCK_CUE_RE = re.compile(r"(?:어지러워\s*쓰러|쓰러질\s*것\s*같|실신|의식이\s*흐려|식은땀|피를\s*토)")

_NEURO_DIRECT_RE = re.compile(r"(?:의식을\s*잃|의식이\s*없|실신했|갑자기\s*쓰러졌|경련이\s*멈추지|발작이\s*멈추지)")
_STROKE_SYMPTOM_RE = re.compile(r"(?:말이\s*어눌|한쪽\s*팔다리|안면\s*마비|얼굴.{0,8}마비)")

_OVERDOSE_RE = re.compile(r"(?:과다\s*복용|한꺼번에\s*(?:수십|너무\s*많)|약통\s*전체|약을\s*너무\s*많이\s*먹)")

EMERGENCY_REDIRECT_MESSAGE = (
    "말씀하신 증상은 즉각적인 응급 처치가 필요한 상황일 수 있습니다.\n\n"
    "- 지금 바로 **119에 연락**하거나 **가장 가까운 응급실**로 이동해 주세요.\n"
    "- 증상이 악화될 수 있으므로 직접 운전하지 말고 주변 사람이나 구급대의 도움을 받으세요.\n"
    "- 복용한 약 이름이나 약 봉투가 있다면 의료진에게 함께 보여 주세요.\n\n"
    "복약 안내 챗봇은 급성 응급 상황을 진단하거나 처치할 수 없습니다."
)


@dataclass(frozen=True, slots=True)
class EmergencyGuardDecision:
    """Deterministic pre-retrieval emergency triage result."""

    is_emergency: bool
    category: str | None = None
    matched_rule: str | None = None
    response_text: str | None = None


def _normalize(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


_EMERGENCY_RULES: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str] | None], ...] = (
    ("anaphylaxis_airway", "anaphylaxis_direct", _ANAPHYLAXIS_DIRECT_RE, None),
    ("anaphylaxis_airway", "facial_swelling_with_airway_distress", _SWELLING_FACE_RE, _AIRWAY_DISTRESS_RE),
    ("anaphylaxis_airway", "acute_airway_distress", _AIRWAY_DISTRESS_RE, _ACUTE_CUE_RE),
    ("cardiovascular_acute", "severe_crushing_chest_pain", _CHEST_SEVERE_RE, None),
    ("cardiovascular_acute", "chest_pain_with_red_flag", _CHEST_PAIN_RE, _CHEST_RED_FLAG_RE),
    ("gi_bleeding_shock", "hematemesis_or_hemoptysis", _HEMATEMESIS_RE, None),
    ("gi_bleeding_shock", "melena_with_shock_cue", _MELENA_RE, _SHOCK_CUE_RE),
    ("neurological_acute", "acute_consciousness_or_seizure", _NEURO_DIRECT_RE, None),
    ("neurological_acute", "acute_stroke_symptom", _STROKE_SYMPTOM_RE, _ACUTE_CUE_RE),
    ("acute_overdose", "acute_medication_overdose", _OVERDOSE_RE, _ACUTE_CUE_RE),
)


def evaluate_chat_emergency_guard(question: str) -> EmergencyGuardDecision:
    """Detect acute medical emergencies before retrieval or LLM generation."""
    norm = _normalize(question)
    if not norm:
        return EmergencyGuardDecision(is_emergency=False)

    for category, rule_name, primary_re, secondary_re in _EMERGENCY_RULES:
        if primary_re.search(norm) and (secondary_re is None or secondary_re.search(norm)):
            return EmergencyGuardDecision(
                is_emergency=True,
                category=category,
                matched_rule=rule_name,
                response_text=EMERGENCY_REDIRECT_MESSAGE,
            )

    return EmergencyGuardDecision(is_emergency=False)
