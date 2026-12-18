from datetime import date
from pathlib import Path
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, HttpUrl, model_validator

from .auth import Input


class LabCriterion(Input):
    kind: Literal["lab"]
    testCode: str = Field(min_length=1, max_length=160)
    flags: list[Literal["low", "high", "critical", "abnormal"]] = Field(min_length=1, max_length=4)


class SymptomCriterion(Input):
    kind: Literal["symptom"]
    phrase: str = Field(min_length=3, max_length=120)


Criterion = Annotated[LabCriterion | SymptomCriterion, Field(discriminator="kind")]


class ClinicalRule(Input):
    conditionId: UUID
    requires: list[Criterion] = Field(min_length=1, max_length=10)
    urgency: Literal["within_24_48_hours", "routine"]
    evidenceStrength: Literal["limited", "moderate", "strong"]
    reasoning: str = Field(min_length=1, max_length=1000)
    visitQuestion: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_criteria(self):
        if len({criterion.model_dump_json() for criterion in self.requires}) != len(self.requires):
            raise ValueError("Clinical rule criteria must be unique.")
        return self


class ClinicalCatalog(Input):
    version: str = Field(min_length=1, max_length=80)
    reviewedOn: date
    reviewReference: HttpUrl
    rules: list[ClinicalRule] = Field(min_length=1, max_length=500)

    @classmethod
    def load(cls, path: Path | None):
        return cls.model_validate_json(path.read_bytes()) if path else None

    def match(self, conn, symptom: str, observations: list[dict]):
        # Text criteria match complete, explicitly entered symptom phrases.
        # Narrative interpretation is outside the rule contract.
        phrases = {" ".join(value.casefold().split()) for value in re.split(r"[,.;\n]+", symptom) if value.strip()}
        matches = []
        for rule in self.rules:
            evidence = []
            for index, criterion in enumerate(rule.requires):
                if isinstance(criterion, LabCriterion):
                    item = next((row for row in observations if row["test_code"] == criterion.testCode
                                 and row["abnormal_flag"] in criterion.flags), None)
                    if item is None:
                        break
                    evidence.append({"kind": "observation", "observationId": str(item["id"])})
                else:
                    phrase = " ".join(criterion.phrase.casefold().split())
                    if phrase not in phrases:
                        break
                    evidence.append({"kind": "symptom", "evidenceId": f"phrase-{index + 1}", "description": criterion.phrase})
            else:
                matches.append((rule, evidence))
        identifiers = [rule.conditionId for rule, _ in matches]
        if not identifiers:
            return []
        rows = conn.execute(
            """SELECT c.id,c.display_name,s.code,s.name FROM conditions c
               JOIN specialties s ON s.code=c.default_specialty_code
               WHERE c.review_status='approved' AND c.catalog_version=%s AND c.id=ANY(%s::uuid[])""",
            (self.version, identifiers),
        ).fetchall()
        by_id = {row["id"]: row for row in rows}
        strength = {"strong": 3, "moderate": 2, "limited": 1}
        order = sorted(matches, key=lambda item: (-strength[item[0].evidenceStrength], -len(item[1]), str(item[0].conditionId)))
        return [(rule, by_id[rule.conditionId], evidence) for rule, evidence in order if rule.conditionId in by_id]
