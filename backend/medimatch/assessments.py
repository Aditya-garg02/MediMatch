import json
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse
from jsonschema import Draft202012Validator

from .auth import Service
from .core import DISCLAIMER, Problem, Services, consent, expect_consent
from .intake import AssessmentInput, TextScreen, UNSUPPORTED_SCRIPT, WriteMember, emergency, require_receipt, text_safety
from .reports import Idempotency, ReadMember, idempotency, owned_report


router = APIRouter()
from . import patterns
from . import decision_support

RULESET = "patterns-2/decision-support-v1"

# Stable IDs designate synthetic hypotheses only. They are never emitted in real report mode.
DEMO_CONDITION = UUID("c0a252d1-1165-41f7-b1a7-ccecafa0753f")
DEMO_SPECIALTY = {"code": "endocrinology", "name": "Endocrinology"}
DEMO_TEXT = "Synthetic demo: my sample report has elevated HbA1c."
DEMO_COLD_TEXT = "Synthetic demo: I have had a mild runny nose, sneezing, and a sore throat for two days."
PRIMARY_CARE = {"code": "primary-care", "name": "Primary care"}
DEMO_COLD_CONDITIONS = (
    ("dff114a1-6a21-4354-a9a4-8b947c0ac9aa", "Common cold",
     "A runny nose, sneezing, and a sore throat over a few days fit this example of a viral cold.",
     "https://www.nhs.uk/conditions/common-cold/"),
    ("afe2c173-588b-4459-8a93-0fe1d318bf3b", "Allergic rhinitis",
     "Nasal allergies can also cause sneezing and a runny nose. Itchy eyes or an exposure pattern would help distinguish them.",
     "https://www.nhs.uk/conditions/allergic-rhinitis/"),
)
EDUCATIONAL_TOPICS = {
    "nasal_symptoms": re.compile(r"\b(?:runny nose|stuffy nose|blocked nose|nasal congestion|sneez(?:e|es|ing))\b", re.I),
    "sore_throat": re.compile(r"\b(?:sore throat|scratchy throat|throat pain)\b", re.I),
    "cough": re.compile(r"\bcough(?:s|ing)?\b", re.I),
    "headache": re.compile(r"\bheadache(?:s)?\b", re.I),
}


# Directory navigation is independent of hypothesis ranking. A known concern can
# identify a service even when there is too little evidence to name a condition.
PRIMARY_CARE_SOURCE = "https://medlineplus.gov/ency/article/001939.htm"
LAB_REVIEW_SOURCE = "https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/"
UROLOGY_SOURCE = "https://www.yorkhospitals.nhs.uk/our-services/a-z-of-services/urology-department/"
SKIN_CONCERN = re.compile(r"\b(?:skin rash|rash(?:es)?|itchy skin|dry skin|acne|pimples?|eczema|psoriasis|hair loss)\b", re.I)
URINARY_CONCERN = re.compile(
    r"\b(?:kidney stones?|bladder stones?|urinary incontinence|urine leak(?:age|s)?|leak(?:ing)? urine|"
    r"weak (?:urine|urinary) stream|recurrent (?:utis?|urinary (?:tract )?infections?)|enlarged prostate)\b", re.I,
)
CONTEXT_UNCERTAIN = re.compile(
    r"\b(?:no|not|never|without|den(?:y|ies|ied)|(?<!have )(?<!has )(?<!\x27ve )had|history|resolved|gone|used to|previously|"
    r"ruled out|family|father|mother|friend|sister|brother|son|daughter|someone)\b|n't\b", re.I,
)
ACUTE_CONTEXT = re.compile(
    r"\b(?:severe|rapidly|sudden(?:ly)?|unbearable|critical|emergency|fever|blood in (?:my |the )?urine|"
    r"(?:unable to|cannot|can't) (?:pee|urinate|pass (?:water|urine)))\b", re.I,
)
PSA_NAMES = {"psa", "total psa", "psa total", "prostate specific antigen", "total prostate specific antigen"}


def current_concerns(text: str) -> list[str]:
    clauses = re.split(r"[.!?;,\n]+|\b(?:but|however)\b", text.replace("’", "'"), flags=re.I)
    return [clause for clause in clauses if not CONTEXT_UNCERTAIN.search(clause)]


def care_navigation(text: str, evidence: list[dict], current: list[str]) -> dict | None:
    """Map reviewed observations or explicit concerns to the scope of a medical service."""
    if ACUTE_CONTEXT.search(text):
        return None
    specialty, url = PRIMARY_CARE, PRIMARY_CARE_SOURCE
    reasoning = "For a non-emergency concern, a general physician can assess the symptoms and coordinate specialist review."
    skin = urinary = dental = False
    for clause in current:
        dental = dental or bool(re.search(r"\b(?:toothache|tooth pain|painful tooth|sore tooth)\b", clause, re.I))
        skin = skin or bool(SKIN_CONCERN.search(clause))
        urinary = urinary or bool(URINARY_CONCERN.search(clause))
    high_psa = any(
        row["abnormal_flag"] == "high" and " ".join((row.get("test_name") or "").casefold().replace("-", " ").split()) in PSA_NAMES
        for row in evidence
    )
    urinary = urinary or high_psa
    if dental and re.search(r"\b(?:swollen|swelling|injury|trauma|swallow|breath\w*)\b", text, re.I):
        return None
    if dental and not (skin or urinary):
        specialty, url = {"code": "dentistry", "name": "Dentistry"}, "https://www.nhs.uk/symptoms/toothache/"
        reasoning = "A dentist can examine the painful tooth and the surrounding gums to look for the cause."
    elif skin and not (urinary or dental):
        specialty, url = {"code": "dermatology", "name": "Dermatology"}, "https://www.aad.org/public/fad/what-is-a-derm"
        reasoning = "A dermatologist evaluates skin, hair and nail concerns like the one mentioned in the description."
    elif urinary and not (skin or dental):
        specialty, url = {"code": "urology", "name": "Urology"}, UROLOGY_SOURCE
        reasoning = ("A urologist can review the PSA result you confirmed as high and discuss its meaning in context."
                     if high_psa else "A urologist evaluates urinary tract and bladder concerns like the one mentioned in the description.")
    elif evidence:
        url = LAB_REVIEW_SOURCE
        reasoning = "The doctor who ordered these tests or a general physician can interpret the reviewed values with your history."
    return {"specialty": specialty, "reasoning": reasoning, "sourceUrl": url}


def base_result(assessment_id: UUID, outcome: str, **more) -> dict:
    return {"assessmentId": str(assessment_id), "outcome": outcome, "disclaimer": DISCLAIMER, **more}


def insufficient(assessment_id: UUID, reason: str, message: str) -> dict:
    return base_result(assessment_id, "insufficient", reason=reason, message=message)


def demo_cold_result(assessment_id: UUID) -> dict:
    evidence = {"kind": "symptom", "evidenceId": "demo-nasal-symptoms",
                "description": "The example describes a runny nose, sneezing, and a sore throat for two days."}
    return base_result(
        assessment_id, "suggestions", urgency="routine", syntheticExample=True, specialty=PRIMARY_CARE,
        questions=["What features would help tell a cold from nasal allergies?"],
        suggestions=[
            {"rank": rank, "conditionId": condition, "name": name, "specialty": PRIMARY_CARE,
             "evidenceStrength": "limited", "reasoning": reasoning, "sourceUrl": url, "evidence": [evidence]}
            for rank, (condition, name, reasoning, url) in enumerate(DEMO_COLD_CONDITIONS, start=1)
        ],
    )


@router.get("/demo/examples/{scenario}")
def public_example(scenario: Literal["symptoms", "report"], svc: Service):
    if not svc.settings.public_demo:
        raise Problem(404, "demo_unavailable", "The public example endpoint is unavailable here.")
    text = DEMO_COLD_TEXT if scenario == "symptoms" else DEMO_TEXT
    result = select_result(uuid4(), True, text, [], False)
    Draft202012Validator({"components": svc.contract["components"], "$ref": "#/components/schemas/CompletedAssessment"}).validate(result)
    return result


def select_result(assessment_id: UUID, synthetic: bool, text: str, evidence: list[dict],
                  document_unclear: bool, *, screen: TextScreen | None = None) -> dict:
    signal = screen if screen is not None else text_safety(text)
    if signal.outcome == "emergency":
        return {"assessmentId": str(assessment_id), **emergency(signal.signs)}
    if signal.outcome == "clarify":
        return insufficient(assessment_id, "ambiguous_signal",
                            "A warning sign was mentioned, but its context is unclear. If you edit your description, say who had it and when.")
    if document_unclear:
        return insufficient(assessment_id, "ambiguous_signal",
                            "The report mentions a possible warning sign. A clinician should review it alongside the current symptoms.")
    if UNSUPPORTED_SCRIPT.search(text):
        return insufficient(assessment_id, "unsupported_language", "This assessment currently supports English symptom text.")
    if any(item["abnormal_flag"] == "critical" for item in evidence):
        return insufficient(assessment_id, "ambiguous_signal",
                            "A confirmed test result is marked critical. Contact the clinician who ordered the test immediately.")
    if not text and not evidence:
        result = insufficient(assessment_id, "missing_context", "There are no confirmed observations to assess.")
        result["careNavigation"] = {"specialty": PRIMARY_CARE, "sourceUrl": LAB_REVIEW_SOURCE,
                                    "reasoning": "Bring the original report to the doctor who ordered it or to a general physician for review."}
        return result
    if synthetic and text.strip() == DEMO_COLD_TEXT and not evidence:
        return demo_cold_result(assessment_id)
    finding = next((item for item in evidence if item["test_code"] == "hba1c" and item["abnormal_flag"] == "high"), None)
    # This rule is a portfolio fixture. Live release requires an independently reviewed clinical catalog.
    if not synthetic or not (finding or text.strip() == DEMO_TEXT):
        result = insufficient(assessment_id, "unsupported_findings", "MediMatch cannot assess these findings reliably.")
        topics = [name for name, pattern in EDUCATIONAL_TOPICS.items() if pattern.search(text)]
        current = current_concerns(text)
        navigation = care_navigation(text, evidence, current)
        code = navigation["specialty"]["code"] if navigation else None
        if code == "dermatology" and any(re.search(r"\brash(?:es)?\b", clause, re.I) for clause in current):
            topics.append("skin_rash")
        if code == "urology" and any(re.search(r"\b(?:urinary incontinence|urine leak(?:age|s)?|leak(?:ing)? urine)\b", clause, re.I) for clause in current):
            topics.append("urine_leakage")
        if topics:
            result["educationalTopics"] = topics
        if navigation:
            result["careNavigation"] = navigation
        return result
    link = {"kind": "observation", "observationId": str(finding["id"])} if finding else {
        "kind": "symptom", "evidenceId": "demo-intake", "description": "Synthetic intake mentions elevated HbA1c."}
    return base_result(
        assessment_id, "suggestions", urgency="routine", syntheticExample=True, specialty=DEMO_SPECIALTY,
        questions=["What does this result mean alongside the rest of my medical history?"],
        suggestions=[{
            "rank": 1, "conditionId": str(DEMO_CONDITION), "name": "Possible abnormal glucose regulation",
            "specialty": DEMO_SPECIALTY, "evidenceStrength": "limited",
            "reasoning": "In this synthetic example, the confirmed finding is flagged as high.",
            "evidence": [link],
        }],
    )


def pattern_result(identifier, review, names):
    def specialty(code):
        return {"code": code, "name": names[code]}
    suggestions = []
    for rank, (_, rule, matched) in enumerate(review["matches"], 1):
        suggestions.append({
            "rank": rank, "conditionId": str(patterns.identifier(rule["icd"])), "name": rule["condition"],
            "specialty": specialty(rule["specialty"]), "evidenceStrength": "limited",
            "reasoning": "The reported pattern includes " + " and ".join(matched) + ". A clinician can check for other causes.",
            "sourceUrl": patterns.source_url(rule),
            "evidence": [{"kind":"symptom","evidenceId":f,"description":f} for f in matched],
        })
    return base_result(identifier,"suggestions",urgency=review["urgency"],specialty=specialty(review["route"]),
                       suggestions=suggestions,patternDetails=review["details"],syntheticExample=True,
                       questions=["What findings would distinguish these possibilities?", "Which tests would change the next step?",
                                  "Which changes should prompt urgent review?"])


def assessment_row(conn, user: UUID, assessment: UUID):
    row = conn.execute(
        """SELECT id,public_result_ciphertext FROM assessments WHERE user_id=%s AND id=%s
           AND (expires_at IS NULL OR expires_at>now())""", (user, assessment),
    ).fetchone()
    if not row:
        raise Problem(404, "assessment_missing", "The assessment is unavailable.")
    return row


def approved_result(svc: Services, conn, identifier, text, evidence):
    matches = svc.clinical_catalog.match(conn, text, evidence)
    if not matches:
        return None
    suggestions, questions, seen = [], [], set()
    for rule, condition, findings in matches:
        if rule.conditionId in seen:
            continue
        seen.add(rule.conditionId)
        suggestions.append({
            "conditionId": str(condition["id"]), "name": condition["display_name"], "rank": len(suggestions) + 1,
            "specialty": {"code": condition["code"], "name": condition["name"]},
            "evidenceStrength": rule.evidenceStrength, "reasoning": rule.reasoning, "evidence": findings,
        })
        questions.append(rule.visitQuestion)
        if len(suggestions) == 5:
            break
    urgent = next((item for item in matches if item[0].urgency == "within_24_48_hours"), None)
    if urgent:
        _, row, _ = urgent
        specialty = {"code": row["code"], "name": row["name"]}
    else:
        specialty = suggestions[0]["specialty"]
    return base_result(identifier, "suggestions", urgency="within_24_48_hours" if urgent else "routine",
                       specialty=specialty, suggestions=suggestions,
                       questions=list(dict.fromkeys(questions)))


@router.post("/assessments", status_code=201)
def assess(payload: AssessmentInput, response: Response, svc: Service, member: WriteMember, key: Idempotency):
    text = getattr(getattr(payload, "symptoms", None), "text", "").strip()
    report_id = getattr(payload, "reportId", None)
    signal = text_safety(text)
    if signal.outcome == "emergency":
        # Safety routing must survive missing consent, rate limits and conflicting idempotency keys.
        return {"assessmentId": str(uuid4()), **emergency(signal.signs)}
    require_receipt(svc, member, payload.screenToken)
    svc.rate("assess", str(member.id), 40, 900)
    # The receipt changes on refresh and is deliberately excluded from the idempotency fingerprint.
    fingerprint = svc.digest("assessment", json.dumps(payload.model_dump(mode="json", exclude={"screenToken"}), sort_keys=True))
    assessment = uuid4()
    with svc.transaction() as conn:
        conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (member.id,))
        expect_consent(conn, member.id)
        identifier = idempotency(conn, member.id, "assess", key, fingerprint, assessment)
        if identifier != assessment:
            saved = assessment_row(conn, member.id, identifier)
            result = svc.decrypt(saved["public_result_ciphertext"])
        else:
            evidence, doc_unclear, demo_report = [], False, False
            if report_id is not None:
                row = owned_report(conn, member.id, report_id, lock=True)
                if row["status"] != "ready" or row["revision"] != payload.reportRevision:
                    raise Problem(409, "report_revision", "Review the latest report revision before continuing.")
                evidence = conn.execute(
                    """SELECT id,test_name,test_code,abnormal_flag FROM extracted_values
                       WHERE report_id=%s AND confirmation IN ('confirmed','corrected') ORDER BY id""", (report_id,),
                ).fetchall()
                report_info = conn.execute("SELECT safety_review_required,synthetic_fixture FROM reports WHERE id=%s",
                                           (report_id,)).fetchone()
                doc_unclear, demo_report = report_info["safety_review_required"], report_info["synthetic_fixture"]
            demo = svc.settings.synthetic_only and (demo_report if report_id is not None else text in (DEMO_TEXT, DEMO_COLD_TEXT))
            symptom_input = getattr(payload, "symptoms", None)
            if demo:
                result = select_result(identifier, demo, text, evidence, doc_unclear, screen=signal)
            else:
                specialty_names = {r["code"]: r["name"] for r in conn.execute("SELECT code,name FROM specialties")}
                result = decision_support.assess(identifier, text, evidence, specialty_names,
                                                 symptom_input.context if symptom_input else None,
                                                 document_unclear=doc_unclear)
            if svc.clinical_catalog and result.get("reason") in {"unsupported_findings", "missing_context"}:
                result = approved_result(svc, conn, identifier, text, evidence) or result
            schema = svc.contract["components"]
            Draft202012Validator({"components": schema, "$ref": "#/components/schemas/CompletedAssessment"}).validate(result)
            save = consent(conn, member.id, "history")
            urgency = result.get("urgency")
            specialty = result.get("specialty", {}).get("code")
            conn.execute(
                """INSERT INTO assessments (id,user_id,report_id,input_kind,outcome,urgency,specialty_code,
                       ruleset_version,expires_at,save_to_history,public_result_ciphertext)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN NULL ELSE now()+interval '24 hours' END,%s,%s)""",
                (identifier, member.id, report_id, payload.inputKind, result["outcome"], urgency, specialty,
                 f"{RULESET}/{svc.clinical_catalog.version}" if svc.clinical_catalog else RULESET,
                 save, save, svc.encrypt(result)),
            )
            if symptom_input:
                conn.execute("UPDATE assessments SET symptom_ciphertext=%s WHERE id=%s",
                             (svc.encrypt(symptom_input.model_dump(mode="json")), identifier))
            for suggestion in result.get("suggestions", []):
                conn.execute(
                    """INSERT INTO assessment_suggestions
                       (assessment_id,condition_id,rank,evidence_strength,specialty_code,rationale_ciphertext)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (identifier, suggestion["conditionId"], suggestion["rank"], suggestion["evidenceStrength"],
                     suggestion["specialty"]["code"], svc.encrypt(suggestion)),
                )
            svc.audit(conn, member.id, "create", "assessment", identifier)
    response.headers["Location"] = f"/api/v1/assessments/{identifier}"
    return result


@router.get("/symptoms/autocomplete")
def symptom_autocomplete(q: str = Query(default="", max_length=100)):
    term = patterns.normalize(q[-100:])
    choices = [f for f in sorted(patterns.FEATURES) if not term or term in f or
               any(term in patterns.normalize(alias) for alias in patterns.ALIASES.get(f, []))]
    return {"items": choices[:12]}


@router.post("/assessments/{assessmentId}/details")
def assessment_details(assessmentId: UUID, svc: Service, member: WriteMember):
    """Stream saved explanations. Optional extraction runs after the quick result."""
    svc.rate("assessment-details", str(member.id), 20, 900)
    with svc.transaction() as conn:
        expect_consent(conn, member.id)
        row = assessment_row(conn, member.id, assessmentId)
        result = svc.decrypt(row["public_result_ciphertext"])
        private = conn.execute("SELECT symptom_ciphertext,input_kind FROM assessments WHERE id=%s", (assessmentId,)).fetchone()
        symptoms = svc.decrypt(private["symptom_ciphertext"]) if private["symptom_ciphertext"] else {}
        external = bool(symptoms.get("externalExtraction") and consent(conn, member.id, "external_processing"))
    def stream():
        for section in ("patternDetails", "questions", "followUpQuestions"):
            if section in result:
                yield "data: " + json.dumps({"section": section, "value": result[section]}) + "\n\n"
        if external:
            if not svc.settings.openai_key or not svc.settings.extraction_model:
                yield "data: " + json.dumps({"section": "extractionStatus",
                                             "value": "The language model is not configured. Offline symptom matching was used."}) + "\n\n"
            features = sorted(patterns.model_features(symptoms["text"], svc.settings))
            with svc.transaction() as conn:
                expect_consent(conn, member.id, "external_processing")
                expect_consent(conn, member.id)
                assessment_row(conn, member.id, assessmentId)
                svc.audit(conn, member.id, "extract", "assessment", assessmentId)
            yield "data: " + json.dumps({"section": "normalizedSymptoms", "value": features}) + "\n\n"
            if features and private["input_kind"] == "symptoms":
                with svc.transaction() as conn:
                    conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (member.id,))
                    expect_consent(conn, member.id, "external_processing")
                    expect_consent(conn, member.id)
                    assessment_row(conn, member.id, assessmentId)
                    conn.execute("SELECT id FROM assessments WHERE id=%s FOR UPDATE", (assessmentId,))
                    names = {r["code"]: r["name"] for r in conn.execute("SELECT code,name FROM specialties")}
                    context = patterns.PatternContext.model_validate(symptoms["context"]) if symptoms.get("context") else None
                    refined = decision_support.assess(assessmentId, symptoms["text"], [], names, context, set(features))
                    Draft202012Validator({"components": svc.contract["components"],
                                          "$ref": "#/components/schemas/CompletedAssessment"}).validate(refined)
                    conn.execute("UPDATE assessments SET public_result_ciphertext=%s,outcome=%s,urgency=%s,specialty_code=%s WHERE user_id=%s AND id=%s",
                                 (svc.encrypt(refined), refined["outcome"], refined.get("urgency"),
                                  refined.get("specialty", {}).get("code"), member.id, assessmentId))
                    conn.execute("DELETE FROM assessment_suggestions WHERE assessment_id=%s", (assessmentId,))
                    for item in refined.get("suggestions", []):
                        conn.execute(
                            """INSERT INTO assessment_suggestions(assessment_id,condition_id,rank,evidence_strength,specialty_code,rationale_ciphertext)
                               VALUES (%s,%s,%s,%s,%s,%s)""",
                            (assessmentId, item["conditionId"], item["rank"], item["evidenceStrength"],
                             item["specialty"]["code"], svc.encrypt(item)))
                yield "data: " + json.dumps({"section": "result", "value": refined}) + "\n\n"
        yield "data: " + json.dumps({"section": "complete", "value": True}) + "\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/assessments/{assessmentId}")
def get_assessment(assessmentId: UUID, svc: Service, member: ReadMember):
    with svc.transaction() as conn:
        row = assessment_row(conn, member.id, assessmentId)
        svc.audit(conn, member.id, "read", "assessment", assessmentId)
    return svc.decrypt(row["public_result_ciphertext"])


@router.delete("/assessments/{assessmentId}", status_code=204)
def delete_assessment(assessmentId: UUID, svc: Service, member: WriteMember):
    with svc.transaction() as conn:
        if conn.execute("DELETE FROM assessments WHERE user_id=%s AND id=%s", (member.id, assessmentId)).rowcount:
            svc.audit(conn, member.id, "delete", "assessment", assessmentId)
