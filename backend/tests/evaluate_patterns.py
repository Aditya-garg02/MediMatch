"""Run the hand-authored synthetic routing benchmark. python -m tests.evaluate_patterns"""
import csv
from collections import Counter
from pathlib import Path
from uuid import UUID

from jsonschema import Draft202012Validator
from medimatch import patterns
from medimatch.assessments import pattern_result
from medimatch.intake import text_safety
from medimatch.main import app

def run():
    rows=list(csv.DictReader(Path(__file__).with_name("symptom_benchmark.psv").open(encoding="utf-8"),delimiter="|"))
    assert len(rows)==100 and len({r["text"] for r in rows})==100
    schema=Draft202012Validator({"components":app.openapi()["components"],"$ref":"#/components/schemas/CompletedAssessment"})
    scores=Counter()
    examples=[]
    failures=[]
    for i,row in enumerate(rows,1):
        text=row["text"]
        # Each vignette carries its own independent answers to the follow-up questions.
        ctx=patterns.PatternContext(ageYears=int(row["age"]),sex=row["sex"],duration=row["duration"],risks=row["risks"].split(","))
        signal=text_safety(text)
        top=[]
        urgency=None
        if signal.outcome=="emergency":
            route="emergency"
        else:
            result=patterns.assessment(text,ctx,set()) if signal.outcome=="continue" else None
            route=result["route"] if result and "matches" in result else "none"
            if route!="none":
                top=[r["icd"] for _,r,_ in result["matches"]]
                urgency=result["urgency"]
                names={r["specialty"]:r["specialty"] for r in patterns.RULES}
                schema.validate(pattern_result(UUID(int=i),result,names))
        if row["condition"] not in {"EMERGENCY","ABSTAIN"}:
            scores["condition cases"]+=1
            scores["specialty matches"]+=int(route==row["specialty"])
            scores["top-three hits"]+=int(row["condition"] in top)
            scores["top-one hits"]+=int(top[:1]==[row["condition"]])
        else:
            scores[row["condition"]+" cases"]+=1
            scores[row["condition"]+" matches"]+=int(route==row["specialty"])
        if row["specialty"]!=route or (row["condition"] not in {"EMERGENCY","ABSTAIN"} and row["condition"] not in top):
            failures.append((i,row["condition"],route,top))
        if i in (1,2,3,7,14,26,31,37,44,52,56): examples.append((i,text,route,urgency,top))
    return scores,examples,failures

if __name__=="__main__":
    scores,examples,failures=run()
    print(dict(scores))
    for row in examples: print(row)
    print("Misses:",failures)
