"""Fast, sourced candidates with explicit evidence strength and safety-first routing."""
from collections import Counter
from math import log2
from time import perf_counter
from uuid import UUID

from . import patterns
from .core import DISCLAIMER
from .intake import emergency, text_safety

LAB_PATTERNS = {
    ("hba1c", "high"): ("E14.9", "Raised blood glucose regulation marker", "endocrinology",
                       "A high HbA1c can reflect persistent raised blood glucose. Repeat or confirmatory testing and your history help distinguish the cause.",
                       "https://medlineplus.gov/lab-tests/hemoglobin-a1c-hba1c-test/"),
    ("creatinine", "high"): ("N18.9", "Reduced kidney filtration or another cause of raised creatinine", "nephrology",
                           "Creatinine can rise with reduced kidney filtration, dehydration or other factors. A single value does not establish chronic kidney disease.",
                           "https://medlineplus.gov/lab-tests/creatinine-test/"),
    ("alt", "high"): ("K76.9", "Liver cell irritation requiring evaluation", "gastroenterology",
                     "A raised ALT/SGPT can occur with several liver conditions. The full liver panel, medicines and history help distinguish the cause.",
                     "https://medlineplus.gov/lab-tests/alt-blood-test/"),
    ("hemoglobin", "low"): ("D64.9", "Anaemia requiring evaluation", "haematology",
                          "Low haemoglobin can occur with iron deficiency, blood loss or other blood conditions. A blood count and clinical history help identify the cause.",
                          "https://medlineplus.gov/lab-tests/hemoglobin-test/"),
    ("tsh", "high"): ("E03.9", "Possible underactive thyroid", "endocrinology",
                     "High TSH can fit an underactive thyroid. Free T4, medicines and clinical context are needed to interpret it.",
                     "https://medlineplus.gov/lab-tests/tsh-thyroid-stimulating-hormone-test/"),
}


def follow_ups(matches: list, features: set[str]) -> list[str]:
    """Choose up to three missing features that best separate the candidate patterns."""
    counts = Counter(f for _, rule, _ in matches[:6] for f in rule["features"].split(",") if f not in features)
    total = min(6, len(matches))
    def information(feature):
        p = counts[feature] / total
        return -p * log2(p) - (1-p) * log2(1-p) if 0 < p < 1 else 0
    return [f"Do you also have {feature}?" for feature in sorted(counts, key=lambda f: (-information(f), f))[:3]]


def assess(identifier: UUID, text: str, observations: list[dict], names: dict[str, str],
           context: patterns.PatternContext | None = None, extra: set[str] | None = None,
           document_unclear: bool = False) -> dict:
    started = perf_counter()
    base = {"assessmentId": str(identifier), "disclaimer": DISCLAIMER}
    signal = text_safety(text)
    if signal.outcome == "emergency":
        return {**base, **emergency(signal.signs)}
    if signal.outcome == "clarify" or document_unclear:
        return {**base, "outcome": "insufficient", "reason": "ambiguous_signal",
                "message": "Clarify who has the warning sign and whether it is happening now. A report warning needs prompt clinician review."}
    if any(row["abnormal_flag"] == "critical" for row in observations):
        return {**base, "outcome": "insufficient", "reason": "ambiguous_signal",
                "message": "A confirmed result is marked critical. Contact the ordering clinician immediately. Call 112 for current emergency symptoms."}
    def specialty(code):
        return {"code": code, "name": names.get(code, code.replace("-", " ").title())}
    suggestions = []
    for row in observations:
        item = LAB_PATTERNS.get((row.get("test_code"), row["abnormal_flag"]))
        if item:
            code, name, route, reason, source = item
            suggestions.append({"rank": len(suggestions)+1, "conditionId": str(patterns.identifier(code)),
                                "name": name, "specialty": specialty(route), "evidenceStrength": "limited",
                                "reasoning": reason, "sourceUrl": source, "matchScore": 0.7,
                                "requiresClinicalReview": True,
                                "evidence": [{"kind": "observation", "observationId": str(row["id"])}]})
    features = patterns.extract(text) | (extra or set())
    if context:
        if "fever" in context.risks: features.add("fever")
        if "flank_pain" in context.risks: features.add("flank pain")
        if "blood" in context.risks: features.add("haematuria")
    matches = patterns.ranked(features, context)
    for score, rule, matched in matches:
        if len(suggestions) >= 3: break
        if any(row["conditionId"] == str(patterns.identifier(rule["icd"])) for row in suggestions): continue
        source = patterns.source_url(rule)
        suggestions.append({"rank": len(suggestions)+1, "conditionId": str(patterns.identifier(rule["icd"])),
                            "name": rule["condition"], "specialty": specialty(rule["specialty"]),
                            "evidenceStrength": "limited", "matchScore": round(min(.85, score / 1.8), 2),
                            "requiresClinicalReview": True,
                            "reasoning": "This may explain " + ", ".join(matched) +
                            ". The pattern needs a clinical examination and context.",
                            "sourceUrl": source,
                            "evidence": [{"kind": "symptom", "evidenceId": f, "description": f} for f in matched]})
    if not suggestions:
        return {**base, "outcome": "insufficient", "reason": "missing_context",
                "message": "Describe where the problem is, how it feels and when it started. Symptoms such as tiredness alone have many possible causes.",
                "careNavigation": {"specialty": specialty("primary-care"),
                                   "reasoning": "The description has no sufficiently specific symptom pattern. A general physician can examine it and select the next investigation.",
                                   "sourceUrl": "https://medlineplus.gov/ency/article/001939.htm"}}
    top = matches[0][1] if matches and not observations else None
    group = top["group"] if top else "metabolic"
    tests, flags = patterns.GROUPS[group]
    urgency = {"today": "same_day", "soon": "within_24_48_hours", "routine": "routine"}.get(top["urgency"] if top else "soon")
    risks = set(context.risks) if context else set()
    current_text = " ".join(patterns.clauses(text))
    if any(word in current_text for word in ("pregnant", "pregnancy", "गर्भवती", "garbhvati")):
        risks.add("pregnancy")
    if any(word in current_text for word in ("diabetic", "diabetes", "मधुमेह")):
        risks.add("diabetes")
    if "rapid_worsening" in risks or (context and context.ageYears < 1 and "fever" in features):
        urgency = "same_day"
    if group == "urinary" and (features & {"fever","flank pain","haematuria"} or
                               risks & {"pregnancy","diabetes"} or
                               context and (context.sex == "male" or context.ageYears < 16 or context.ageYears >= 65)):
        urgency = "same_day"
    if "pregnancy" in risks and group == "pelvic": urgency = "same_day"
    route = suggestions[0]["specialty"]
    if context and context.ageYears < 16: route = specialty("paediatrics")
    return {**base, "outcome": "suggestions", "urgency": urgency, "specialty": route,
            "suggestions": suggestions[:3],
            "questions": ["What findings would distinguish these possible causes?",
                          "Which tests are appropriate for my symptoms and history?",
                          "Which changes need urgent review?"],
            "patternDetails": {"tests": tests, "redFlags": flags, "concerns": [],
                               "advice": "Take your symptom timeline and previous reports to the appointment."},
            "followUpQuestions": follow_ups(matches, features) if not observations else [],
            "engineVersion": patterns.VERSION,
            "latencyMs": round((perf_counter()-started)*1000, 2)}
