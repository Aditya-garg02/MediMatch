from uuid import UUID

from jsonschema import Draft202012Validator
import pytest

from medimatch import decision_support, patterns
from medimatch.main import app
from medimatch.etl.specialty_inference import infer
from medimatch.reports import normalized
from medimatch.symptom_language import aliases

NAMES = {row["specialty"]: row["specialty"] for row in patterns.RULES}
SCHEMA = Draft202012Validator({"components": app.openapi()["components"],
                              "$ref": "#/components/schemas/CompletedAssessment"})


@pytest.mark.parametrize("text,specialty", [
    ("Burning urination", "urology"), ("red eye", "ophthalmology"),
    ("My vision is blurry", "ophthalmology"), ("I have back pain", "orthopaedics"),
    ("knee pain", "orthopaedics"), ("joint stiffness", "orthopaedics"),
    ("sports injury", "orthopaedics"), ("skin rash", "dermatology"),
    ("पेशाब में जलन", "urology"), ("aankh lal", "ophthalmology"),
    ("ghutne mein dard", "orthopaedics"), ("मेरे को कमर दर्द", "orthopaedics"),
    ("bukhar nahi hai lekin peshab mein jalan", "urology"),
])
def test_single_symptom_real_mode(text, specialty):
    result = decision_support.assess(UUID(int=1), text, [], NAMES)
    assert result["outcome"] == "suggestions"
    assert result["specialty"]["code"] == specialty
    assert len(result["followUpQuestions"]) <= 3
    SCHEMA.validate(result)


@pytest.mark.parametrize("code,flag,specialty", [
    ("hba1c","high","endocrinology"), ("creatinine","high","nephrology"),
    ("alt","high","gastroenterology"), ("hemoglobin","low","haematology"),
])
def test_reviewed_reports_have_sourced_candidates(code, flag, specialty):
    result = decision_support.assess(UUID(int=1), "", [
        {"id": UUID(int=2), "test_code": code, "abnormal_flag": flag}], NAMES)
    assert result["specialty"]["code"] == specialty
    SCHEMA.validate(result)


def test_safety_before_scoring_and_negated_symptoms():
    assert decision_support.assess(UUID(int=1), "Chest pain and skin rash", [], NAMES)["outcome"] == "emergency"
    assert "dysuria" not in patterns.extract("No burning urination. I have knee pain.")
    assert sum(len(phrases) for phrases in aliases().values()) >= 500
    assert normalized("Creatinine", "2.1", "mg/dL", "0.6-1.2", None)[-1] == "high"


def test_synthetic_benchmark_emergency_recall_and_required_routes():
    from tests.evaluate_decision_support import evaluate
    report = evaluate()
    assert report["cases"] == 300
    assert report["emergencyRecall"] == 1
    assert report["specialistAccuracy"] >= .98
    assert report["top3ConditionAccuracy"] >= .98


def test_external_extractor_only_accepts_known_features_and_exact_current_quotes(monkeypatch):
    import json
    from types import SimpleNamespace
    from pydantic import SecretStr
    rows = [{"feature": "dysuria", "quote": "urine burns"}]
    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"findings": rows})}}]}
    monkeypatch.setattr(patterns.httpx, "post", lambda *args, **kwargs: Response())
    settings = SimpleNamespace(openai_key=SecretStr("fixture"), extraction_model="fixture")
    assert patterns.model_features("My urine burns", settings) == {"dysuria"}
    rows[:] = [{"feature": "invented-feature", "quote": "urine burns"}]
    assert patterns.model_features("My urine burns", settings) == set()
    rows[:] = [{"feature": "dysuria", "quote": "urine burns"}]
    assert patterns.model_features("No urine burns", settings) == set()


@pytest.mark.parametrize("name,code", [
    ("Bansal Eye Hospital", "ophthalmology"), ("Sharma Physiotherapy", "physiotherapy"),
    ("नेत्र चिकित्सालय", "ophthalmology"), ("Dental Clinic", "dentistry"),
    ("Maternity Hospital", "obstetrics-gynaecology"),
])
def test_inference_preserves_name_evidence(name, code):
    tag = next(tag for tag in infer(name) if tag["code"] == code)
    assert tag["method"] == "facility_name"
    assert tag["matchedText"] in name
    assert 0 < tag["confidence"] < .85
    assert infer("Generic Multispecialty Hospital") == []
    assert "orthopaedics" not in {t["code"] for t in infer("Orthodontic Dental Clinic")}
    assert "physiotherapy" not in {t["code"] for t in infer("Alcohol Addiction Rehabilitation Centre")}
