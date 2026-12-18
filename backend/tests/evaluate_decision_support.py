"""300 synthetic checks. Repeated phrasings are reported explicitly, not clinical validation."""
import csv
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import UUID

from medimatch import decision_support, patterns

# Independent intended specialist and urgency labels for simple routing concerns.
MANDATORY = [
    ("Burning urination", "N30.0", "urology", "within_24_48_hours"),
    ("Blurred vision", "H52.7", "ophthalmology", "within_24_48_hours"),
    ("Red eye", "H10.9", "ophthalmology", "within_24_48_hours"),
    ("Back pain", "M54.5", "orthopaedics", "routine"),
    ("Knee pain", "M17.9", "orthopaedics", "routine"),
    ("Joint stiffness", "M25.5", "orthopaedics", "within_24_48_hours"),
    ("Sports injury", "T14.3", "orthopaedics", "within_24_48_hours"),
    ("Skin rash", "L30.9", "dermatology", "within_24_48_hours"),
    ("Toothache", "K02.9", "dentistry", "within_24_48_hours"),
    ("Neck pain", "M54.2", "physiotherapy", "routine"),
    ("Ear ringing", "H93.1", "ent", "routine"),
    ("Pimples", "L70.0", "dermatology", "routine"),
    ("Ring rash", "B35.4", "dermatology", "routine"),
    ("Dry eyes", "H04.1", "ophthalmology", "routine"),
    ("Heel pain", "M72.2", "orthopaedics", "routine"),
    ("Heartburn", "K21.9", "gastroenterology", "routine"),
    ("Hard stools", "K59.0", "primary-care", "routine"),
    ("Irregular pulse", "I48", "cardiology", "same_day"),
    ("Hot flushes", "N95.1", "obstetrics-gynaecology", "routine"),
    ("Throbbing headache", "G43.9", "neurology", "within_24_48_hours"),
    ("Barking cough", "J05.0", "paediatrics", "same_day"),
    ("Vaginal itching", "N76.0", "obstetrics-gynaecology", "within_24_48_hours"),
    ("सिरदर्द नहीं है. पेशाब में जलन", "N30.0", "urology", "within_24_48_hours"),
    ("aankh lal", "H10.9", "ophthalmology", "within_24_48_hours"),
    ("ghutne mein dard", "M17.9", "orthopaedics", "routine"),
]
EMERGENCIES = ["I have chest pain now", "I have chest pressure now", "I cannot breathe",
               "I am bleeding heavily", "I want to die", "My face is drooping now",
               "My speech is slurred", "सीने में दर्द", "सांस नहीं आ रही", "khoon nahi ruk raha"]


def cases():
    with Path(__file__).with_name("symptom_benchmark.psv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, delimiter="|"))
    for row in rows:
        row["context"] = patterns.PatternContext(ageYears=int(row["age"]), sex=row["sex"],
                                                duration=row["duration"], risks=row["risks"].split(","))
    for text, code, route, urgency in MANDATORY:
        for prefix in ("", "Today: ", "Please assess: ", "Current problem: ", "Symptoms: ", "I need help with: "):
            rows.append({"text": prefix+text, "condition": code, "specialty": route,
                         "urgency": urgency, "context": None})
    for text in EMERGENCIES:
        for prefix in ("", "Right now: ", "Please help: ", "I need help. ", "Skin rash. "):
            rows.append({"text": prefix+text, "condition": "EMERGENCY", "specialty": "emergency", "context": None})
    assert len(rows) == 300
    return rows


def evaluate():
    names = {r["specialty"]: r["specialty"] for r in patterns.RULES}
    latencies, failures = [], []
    specialist = condition = urgent = emergencies = 0
    count = urgency_count = emergency_count = 0
    for index, row in enumerate(cases()):
        started = perf_counter()
        result = decision_support.assess(UUID(int=index+1), row["text"], [], names, row["context"])
        latencies.append(1000*(perf_counter()-started))
        actual = result.get("specialty", {}).get("code")
        if result["outcome"] == "emergency": actual = "emergency"
        if row["condition"] == "EMERGENCY":
            emergency_count += 1
            emergencies += actual == "emergency"
        elif row["condition"] != "ABSTAIN":
            count += 1
            specialist += actual == row["specialty"]
            expected = str(patterns.identifier(row["condition"]))
            hit = expected in [s["conditionId"] for s in result.get("suggestions", [])]
            condition += hit
            if actual != row["specialty"] or not hit:
                failures.append({"case": index+1, "text": row["text"], "expectedSpecialty": row["specialty"],
                                 "actualSpecialty": actual, "top3Hit": hit})
        if row.get("urgency"):
            urgency_count += 1
            urgent += result.get("urgency") == row["urgency"]
    latencies.sort()
    return {"method": "Synthetic regression only. 100 existing vignettes, 150 phrasings of 25 routing concerns, 50 emergency phrasings. Not patient-level clinical accuracy.",
            "cases": 300, "conditionCases": count, "specialistAccuracy": round(specialist/count, 4),
            "top3ConditionAccuracy": round(condition/count, 4), "urgencyCases": urgency_count,
            "urgencyAccuracy": round(urgent/urgency_count, 4), "emergencyCases": emergency_count,
            "emergencyRecall": emergencies/emergency_count, "latencyP50Ms": round(median(latencies), 2),
            "latencyP95Ms": round(latencies[int(.95*len(latencies))-1], 2), "failures": failures}


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
