from types import SimpleNamespace
from uuid import UUID, uuid4

from medimatch.assessments import approved_result
from medimatch.clinical import ClinicalCatalog


class CatalogRows:
    def __init__(self, conditions):
        self.conditions = conditions
        self.query = None

    def execute(self, sql, values):
        assert "review_status='approved'" in sql
        self.query = values
        return self

    def fetchall(self):
        _, ids = self.query
        return [row for row in self.conditions if row["id"] in ids]


def catalog_fixture():
    rules = []
    for index in range(1, 8):
        rules.append({
            "conditionId": str(UUID(int=index)), "requires": [{"kind": "symptom", "phrase": "synthetic phrase"}],
            "urgency": "within_24_48_hours" if index == 6 else "routine",
            "evidenceStrength": "limited" if index == 6 else "strong",
            "reasoning": "Synthetic reviewed reason.", "visitQuestion": "What information should I bring?",
        })
    return ClinicalCatalog.model_validate({"version": "test-v1", "reviewedOn": "2026-01-01",
        "reviewReference": "https://example.test/review", "rules": rules})


def test_clinical_approval_filter_ranking_and_urgency_are_independent():
    catalog = catalog_fixture()
    db = CatalogRows([{"id": UUID(int=i), "display_name": f"Fixture {i}", "code": f"s{i}", "name": f"Specialty {i}"}
                      for i in range(1, 7)])
    svc = SimpleNamespace(clinical_catalog=catalog)
    result = approved_result(svc, db, uuid4(), "Synthetic phrase", [])
    assert db.query[0] == "test-v1"
    assert len(result["suggestions"]) == 5
    assert [item["rank"] for item in result["suggestions"]] == [1, 2, 3, 4, 5]
    assert str(UUID(int=7)) not in {item["conditionId"] for item in result["suggestions"]}
    assert result["urgency"] == "within_24_48_hours"
    assert result["specialty"]["code"] == "s6"


def test_clinical_rule_does_not_infer_affirmation_from_a_negated_phrase():
    assert catalog_fixture().match(CatalogRows([]), "I do not have the synthetic phrase", []) == []
