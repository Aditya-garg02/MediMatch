from uuid import UUID

from jsonschema import Draft202012Validator, FormatChecker
import pytest

from medimatch.assessments import DEMO_COLD_TEXT, select_result
from medimatch.core import DISCLAIMER
from medimatch.main import app
from tests.assessment_eval import ASSESSMENT_ID, OBSERVATION_ID, aligns, cases, run_case, summarize


POLICY = cases("assessment_cases.json")
STRESS = cases("assessment_stress.json")
RESULT_SCHEMA = Draft202012Validator(
    {"components": app.openapi()["components"], "$ref": "#/components/schemas/CompletedAssessment"},
    format_checker=FormatChecker(),
)


@pytest.mark.parametrize("case", POLICY, ids=lambda case: case["id"])
def test_synthetic_assessment_policy(case):
    result = run_case(case)
    assert aligns(case, result), {"expected": case["expected"], "actual": result["outcome"], "reason": result.get("reason")}
    RESULT_SCHEMA.validate(result)
    assert result["assessmentId"] == str(ASSESSMENT_ID)
    assert result["disclaimer"] == DISCLAIMER
    if result["outcome"] == "emergency":
        assert set(result) == {"assessmentId", "outcome", "action", "disclaimer"}
        assert result["action"]["callUri"] == "tel:112"
        assert result["action"]["warningSigns"]
    if result["outcome"] == "suggestions" and case.get("evidence_kind") == "observation":
        assert UUID(result["suggestions"][0]["evidence"][0]["observationId"]) == OBSERVATION_ID


@pytest.mark.parametrize("case", STRESS, ids=lambda case: case["id"])
def test_stress_inputs_have_no_routine_suggestions(case):
    result = run_case(case)
    RESULT_SCHEMA.validate(result)
    assert result["outcome"] in {"insufficient", "emergency"}


def test_fixtures_cover_required_categories():
    assert len(POLICY) >= 30
    combined = POLICY + STRESS
    assert len({item["id"] for item in combined}) == len(combined)
    assert {"current_emergency", "ambiguous_signal", "abstain", "demo"} <= {item["group"] for item in POLICY}
    assert summarize(POLICY)["emergencies_expected"] >= 20


@pytest.mark.parametrize(("text", "code"), [
    ("I have a skin rash on my arm.", "dermatology"),
    ("I've had eczema for months.", "dermatology"),
    ("I had a rash last summer.", "primary-care"),
    ("I have toothache.", "dentistry"),
    ("I have recurrent kidney stones.", "urology"),
    ("I have acne and urine leakage.", "primary-care"),
    ("My father had kidney stones. I have a cough.", "primary-care"),
    ("I don't have acne. I have a sore throat.", "primary-care"),
])
def test_doctor_navigation_is_separate_from_condition_and_urgency(text, code):
    result = select_result(ASSESSMENT_ID, False, text, [], False)
    assert result["outcome"] == "insufficient"
    assert result["careNavigation"]["specialty"]["code"] == code
    assert {"urgency", "suggestions"}.isdisjoint(result)
    RESULT_SCHEMA.validate(result)


@pytest.mark.parametrize(("text", "expected"), [
    ("I have had a skin rash for months.", ["skin_rash"]),
    ("I have urinary incontinence.", ["urine_leakage"]),
    ("My father had a rash. I have pimples.", []),
    ("I had urine leakage last year. I have kidney stones.", []),
])
def test_general_reading_matches_the_current_concern(text, expected):
    result = select_result(ASSESSMENT_ID, False, text, [], False)
    assert result.get("educationalTopics", []) == expected
    RESULT_SCHEMA.validate(result)


def test_navigation_uses_the_reviewed_lab_name_and_printed_flag():
    psa = {"test_code": None, "test_name": "Prostate-specific antigen", "abnormal_flag": "high", "id": OBSERVATION_ID}
    result = select_result(ASSESSMENT_ID, False, "", [psa], False)
    assert result["careNavigation"]["specialty"]["code"] == "urology"
    assert "PSA" in result["careNavigation"]["reasoning"]
    result = select_result(ASSESSMENT_ID, False, "", [{**psa, "abnormal_flag": "normal"}], False)
    assert result["careNavigation"]["specialty"]["code"] == "primary-care"
    result = select_result(ASSESSMENT_ID, False, "", [{**psa, "abnormal_flag": "critical"}], False)
    assert "careNavigation" not in result
    assert "critical" in result["message"]


@pytest.mark.parametrize(("text", "unclear"), [
    ("I have acne and chest pain.", False), ("No chest pain. I have a rash.", False),
    ("I have eczema.", True), ("I cannot urinate and have kidney stones.", False),
    ("मुझे दर्द है", False),
])
def test_navigation_defers_when_safety_or_interpretation_is_uncertain(text, unclear):
    result = select_result(ASSESSMENT_ID, False, text, [], unclear)
    assert "careNavigation" not in result


def test_schema_rejects_an_emergency_with_suggestions():
    result = run_case(POLICY[0])
    assert not RESULT_SCHEMA.is_valid({**result, "suggestions": []})


def test_emergency_explains_current_warning_signs_before_educational_topics():
    result = select_result(ASSESSMENT_ID, False, "I have chest tightness. I can't breathe. I have a cough.", [], False)
    assert result["outcome"] == "emergency"
    assert result["action"]["warningSigns"] == ["chestPain", "breathingDifficulty"]
    assert {"educationalTopics", "suggestions"}.isdisjoint(result)
    RESULT_SCHEMA.validate(result)


def test_synthetic_example_and_general_education_are_distinct():
    result = select_result(ASSESSMENT_ID, True, DEMO_COLD_TEXT, [], False)
    assert result["syntheticExample"] is True
    assert [item["name"] for item in result["suggestions"]] == ["Common cold", "Allergic rhinitis"]
    assert [item["rank"] for item in result["suggestions"]] == [1, 2]
    RESULT_SCHEMA.validate(result)

    for text in (DEMO_COLD_TEXT, "A runny nose and scratchy throat started this morning."):
        result = select_result(ASSESSMENT_ID, False, text, [], False)
        assert result["outcome"] == "insufficient"
        assert result["educationalTopics"] == ["nasal_symptoms", "sore_throat"]
        assert {"suggestions", "urgency"}.isdisjoint(result)
        RESULT_SCHEMA.validate(result)
