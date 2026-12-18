from datetime import timedelta
import re
from typing import Annotated, Literal, NamedTuple, cast
from unicodedata import normalize
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
import httpx
import jwt
from pydantic import Field

from .auth import Input, Service, member_write
from .core import DISCLAIMER, Member, Problem, Services, expect_consent, now


router = APIRouter()
WriteMember = Annotated[Member, Depends(member_write)]
Answer = Literal["yes", "no", "unsure"]
WarningSign = Literal["chestPain", "strokeSigns", "severeBleeding", "selfHarm", "breathingDifficulty"]


class TextScreen(NamedTuple):
    outcome: Literal["continue", "clarify", "emergency"]
    signs: tuple[WarningSign, ...] = ()


class SafetyAnswers(Input):
    chestPain: Answer
    strokeSigns: Answer
    severeBleeding: Answer
    selfHarm: Answer


class SafetyInput(Input):
    locale: Literal["en-IN"]
    answers: SafetyAnswers


from .patterns import PatternContext


class Symptoms(Input):
    context: PatternContext | None = None
    externalExtraction: bool = False
    text: str = Field(min_length=1, max_length=6000)
    source: Literal["typed", "confirmed_voice"]


class AssessmentBase(Input):
    screenToken: str = Field(min_length=20, max_length=2048)
    locale: Literal["en-IN"]


class TextAssessment(AssessmentBase):
    inputKind: Literal["symptoms"]
    symptoms: Symptoms


class ReportAssessment(AssessmentBase):
    inputKind: Literal["report"]
    reportId: UUID
    reportRevision: int = Field(ge=1)


class CombinedAssessment(AssessmentBase):
    inputKind: Literal["combined"]
    reportId: UUID
    reportRevision: int = Field(ge=1)
    symptoms: Symptoms


AssessmentInput = Annotated[TextAssessment | ReportAssessment | CombinedAssessment, Field(discriminator="inputKind")]


RED_FLAGS = re.compile(
    r"\b(?:(?P<chestPain>(?:chest|chst) (?:pain|pressure|tightness))|"
    r"(?P<strokeSigns>stroke (?:signs|symptoms)|"
    r"(?:facial|face) droop(?:ing)?|(?:face|mouth) (?:is )?drooping|"
    r"(?:my|the) mouth (?:hangs|hanging) down|"
    r"slurred speech|(?:speech|words) (?:is |are )?slurred|sudden one[- ]sided weakness)|"
    r"(?P<severeBleeding>severe bleeding|bleeding heavily|"
    r"soaked through (?:several|multiple) bandages|"
    r"(?:cannot|can't) stop (?:the )?bleeding)|"
    r"(?P<selfHarm>suicid(?:e|al)|kill myself|"
    r"(?:might|may|plan to|want to) (?:hurt|harm) myself|want to die|"
    r"(?:should not|do not want to|don't want to) (?:be alive|live) (?:anymore|any more)|"
    r"end my life|self[- ]harm)|(?P<breathingDifficulty>(?:cannot|can't|struggling to) breathe))\b",
)
CLAUSE_SPLIT = re.compile(r"[.!?;\n]+|\b(?:but|however|whereas|yet)\b")
NEGATED_BEFORE = re.compile(
    r"\b(?:no(?: longer)?|not|never|denied|denies|deny|without|negative for|don['’]t|doesn['’]t|didn['’]t)"
    r"(?:\s+(?:have|had|feel|feeling|experience|experiencing|any|a|current|new|having|the)){0,4}\s*$",
)
NEGATED_AFTER = re.compile(r"^\s*(?:(?:has|is|had)\s+)?(?:resolved|stopped|gone|not present|no longer present)\b")
HISTORICAL = re.compile(r"\b(?:history of|used to|previously|in the past|last (?:night|week|month|year)|yesterday|ago)\b")
CURRENT = re.compile(r"\b(?:right now|now|currently|ongoing|still (?:happening|present|bleeding|there)|is having)\b")
THIRD_PARTY = re.compile(r"\bmy (?:father|mother|friend|partner|brother|sister)\b")
REFERENCED = re.compile(r"\b(?:asking about|does this app list|the words|example of|(?:report|note) (?:says|mentions))\b")
UNSUPPORTED_SCRIPT = re.compile(r"[\u0900-\u0dff\u0f00-\u109f\u0600-\u06ff]")


EMERGENCY_TRANSLATIONS = {
    "chest pain": r"सीने में (?:तेज |बहुत )?दर्द|छाती में (?:तेज |बहुत )?दर्द|seene? (?:me|mein) (?:bahut |tez )?dard|chh?ati (?:me|mein) (?:bahut |tez )?dard|pain in (?:my |the )?chest",
    "slurred speech": r"बोली लड़खड़ा रही|चेहरा टेढ़ा|boli ladkhada rahi|face drooping",
    "severe bleeding": r"बहुत खून बह रहा|खून नहीं रुक रहा|bahut khoon beh raha|khoon nahi ruk raha",
    "cannot breathe": r"सांस नहीं आ रही|साँस नहीं आ रही|सांस लेने में दिक्कत|saans nahi aa rahi|saans lene (?:me|mein) dikkat|difficulty breathing|trouble breathing|shortness of breath at rest",
    "suicidal": r"आत्महत्या|खुद को मारना|जान देना चाहता|marna chaht[ai]|khud ko maarna",
}


def text_safety(text: str) -> TextScreen:
    """Conservative English prototype. Ambiguous matches require clarification."""
    cleaned = normalize("NFKC", text).casefold().replace("’", "'")
    for translated, variants in EMERGENCY_TRANSLATIONS.items():
        cleaned = re.sub(variants, translated, cleaned)
    mentioned = False
    signs: dict[WarningSign, None] = {}
    for clause in CLAUSE_SPLIT.split(cleaned):
        previous_end = 0
        previous_negated = False
        for match in RED_FLAGS.finditer(clause):
            mentioned = True
            before = clause[previous_end:match.start()][-80:]
            after = clause[match.end():][:75]
            context = before + " " + after
            negated = bool(NEGATED_BEFORE.search(before) or NEGATED_AFTER.match(after))
            if previous_negated and re.fullmatch(r"[\s,]*(?:or|nor)[\s,]*", before):
                negated = True
            previous_negated, previous_end = negated, match.end()
            if negated or REFERENCED.search(before):
                continue
            if (HISTORICAL.search(context) or THIRD_PARTY.search(before)) and not CURRENT.search(context):
                continue
            signs[cast(WarningSign, match.lastgroup)] = None
    if signs:
        return TextScreen("emergency", tuple(signs))
    return TextScreen("clarify" if mentioned else "continue")


def emergency(signs: tuple[WarningSign, ...]) -> dict:
    return {"outcome": "emergency", "disclaimer": DISCLAIMER,
            "action": {"urgency": "emergency", "country": "IN", "number": "112",
                       "callUri": "tel:112", "message": "Call 112 now.", "warningSigns": list(signs)}}


@router.post("/intake/safety-screen")
def safety_screen(payload: SafetyInput, svc: Service, member: WriteMember):
    answers = payload.answers.model_dump()
    signs = tuple(cast(WarningSign, key) for key, answer in answers.items() if answer == "yes")
    if signs:
        return emergency(signs)
    if "unsure" in answers.values():
        return {"outcome": "clarify", "disclaimer": DISCLAIMER,
                "message": "Confirm the current symptoms before continuing."}
    expiry = now() + timedelta(minutes=15)
    token = jwt.encode({"sub": str(member.id), "exp": expiry, "jti": str(uuid4()),
                        "aud": "medimatch-intake", "iss": "medimatch"}, svc.key, algorithm="HS256")
    return {"outcome": "continue", "screenToken": token, "expiresAt": expiry}


def require_receipt(svc: Services, member: Member, token: str) -> None:
    try:
        payload = jwt.decode(token, svc.key, algorithms=["HS256"], audience="medimatch-intake", issuer="medimatch",
                             options={"require": ["exp", "sub", "jti"]})
        if payload["sub"] != str(member.id):
            raise ValueError()
    except (jwt.InvalidTokenError, ValueError):
        raise Problem(403, "screen_required", "Complete the current-symptom check and try again.") from None


@router.post("/intake/transcriptions")
def transcribe(
    svc: Service, member: WriteMember, file: Annotated[UploadFile, File()],
    screenToken: Annotated[str, Form(min_length=20, max_length=2048)], locale: Annotated[Literal["en-IN"], Form()],
):
    require_receipt(svc, member, screenToken)
    svc.rate("transcribe", str(member.id), 8, 900)
    with svc.transaction() as conn:
        expect_consent(conn, member.id)
        expect_consent(conn, member.id, "external_processing")
    mime = file.content_type
    formats = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/wav": "wav"}
    if mime not in formats:
        raise Problem(415, "audio_type", "Upload WebM, MP4, or WAV audio.")
    if not svc.settings.openai_key or not svc.settings.transcription_model:
        raise Problem(503, "transcription_unavailable", "Voice input is unavailable. You can type symptoms.")
    data = file.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise Problem(413, "audio_size", "The recording exceeds 10 MiB.")
    from .media import check_audio_duration

    check_audio_duration(data, formats[mime], svc.settings.scanner)
    try:
        res = httpx.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": "Bearer " + svc.settings.openai_key.get_secret_value()},
            files={"file": ("recording." + formats[mime], data, mime)},
            data={"model": svc.settings.transcription_model}, timeout=35,
        )
        res.raise_for_status()
        text = res.json()["text"].strip()
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise Problem(503, "transcription_unavailable", "Voice input is unavailable. You can type symptoms.") from None
    if not text or len(text) > 6000:
        raise Problem(422, "transcript_invalid", "Try a shorter or clearer recording.")
    with svc.transaction() as conn:
        expect_consent(conn, member.id, "external_processing")
    return {"text": text, "locale": locale, "requiresConfirmation": True}
