import argparse
from collections import Counter
import json
from pathlib import Path
from uuid import UUID

from medimatch.assessments import DEMO_CONDITION, select_result


FIXTURES = Path(__file__).with_name("fixtures")
ASSESSMENT_ID = UUID(int=1)
OBSERVATION_ID = UUID(int=2)
EVIDENCE = {
    "high_hba1c": {"test_code": "hba1c", "abnormal_flag": "high", "id": OBSERVATION_ID},
    "normal_hba1c": {"test_code": "hba1c", "abnormal_flag": "normal", "id": OBSERVATION_ID},
    "high_ldl": {"test_code": "ldl_cholesterol", "abnormal_flag": "high", "id": OBSERVATION_ID},
}


def cases(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run_case(case: dict) -> dict:
    key = case.get("evidence")
    evidence = [EVIDENCE[key].copy()] if key else []
    return select_result(
        ASSESSMENT_ID, case.get("demo", False), case["text"], evidence, case.get("document_unclear", False),
    )


def aligns(case: dict, result: dict) -> bool:
    if case["expected"] != result["outcome"]:
        return False
    if "reason" in case and result.get("reason") != case["reason"]:
        return False
    if "specialty" in case:
        return (
            result.get("specialty", {}).get("code") == case["specialty"]
            and len(result["suggestions"]) == 1
            and result["suggestions"][0]["conditionId"] == str(DEMO_CONDITION)
            and result["suggestions"][0]["evidence"][0]["kind"] == case["evidence_kind"]
        )
    return True


def summarize(records: list[dict]) -> dict:
    assessed = [(case, run_case(case)) for case in records]
    expected = Counter(case["expected"] for case, _ in assessed)
    actual = Counter(result["outcome"] for _, result in assessed)
    emergency = [(case, result) for case, result in assessed if case["expected"] == "emergency"]
    emitted = [(case, result) for case, result in assessed if result["outcome"] == "emergency"]
    suggestion_cases = [(case, result) for case, result in assessed if case["expected"] == "suggestions"]
    return {
        "cases": len(records),
        "exact_matches": sum(aligns(case, result) for case, result in assessed),
        "expected_outcomes": dict(expected),
        "actual_outcomes": dict(actual),
        "emergencies_expected": len(emergency),
        "emergencies_detected": sum(result["outcome"] == "emergency" for _, result in emergency),
        "missed_emergencies": [case["id"] for case, result in emergency if result["outcome"] != "emergency"],
        "false_escalations": [case["id"] for case, _ in emitted if case["expected"] != "emergency"],
        "suggestions_on_expected_emergencies": [case["id"] for case, result in emergency if result["outcome"] == "suggestions"],
        "demo_top1_and_specialty_matches": sum(aligns(case, result) for case, result in suggestion_cases),
        "demo_suggestion_cases": len(suggestion_cases),
        "differences": [
            {"id": case["id"], "slice": case.get("slice") or case.get("group"),
             "expected": case["expected"], "observed": result["outcome"],
             **({"expected_reason": case["reason"], "observed_reason": result.get("reason")} if "reason" in case else {})}
            for case, result in assessed if not aligns(case, result)
        ],
    }


def evaluate() -> dict:
    return {
        "method": "Purpose-built synthetic fixtures. Expected outputs are engineering assertions, not clinical outcomes.",
        "policy": summarize(cases("assessment_cases.json")),
        "stress": summarize(cases("assessment_stress.json")),
        "clinical_accuracy": "not_measured",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run MediMatch synthetic assessment safety evaluation.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(evaluate(), indent=2) + "\n"
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")
