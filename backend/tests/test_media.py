from decimal import Decimal
import json

from cryptography.fernet import Fernet
import httpx
import pytest

from medimatch.core import Problem, Settings
from medimatch.media import check_audio_duration, check_signature, lab_rows, model_lab_rows, redacted_rows
from medimatch.reports import normalized


@pytest.mark.parametrize(("raw", "unit", "relation", "canonical"), [
    ("6.1", "%", "=", Decimal("6.1")), ("< 6.1", "%", "<", None),
    (">= 6.1", "%", ">=", None), ("6.1", "mg/dL", "=", None),
    ("6,1", "%", None, None), ("7.5e2", "%", None, None),
])
def test_numeric_normalization_does_not_infer_units(raw, unit, relation, canonical):
    code, _, operator, value, recognized_unit, low, high, flag = normalized("HbA1c", raw, unit, "4.0 – 5.6", "H")
    assert (code, operator, value, recognized_unit, low, high, flag) == (
        "hba1c", relation, canonical, "%" if canonical is not None else None, Decimal("4.0"), Decimal("5.6"), "high",
    )


def test_inverted_ranges_do_not_get_reordered():
    result = normalized("HbA1c", "6.1", "%", "9.0 - 3.0", "critical")
    assert result[-3:] == (None, None, "critical")


@pytest.mark.parametrize(("mime", "data"), [
    ("application/pdf", b"%PDF-1.4"), ("image/jpeg", b"\xff\xd8\xff"),
    ("image/png", b"\x89PNG\r\n\x1a\n"),
])
def test_supported_magic(mime, data):
    check_signature(mime, data)


@pytest.mark.parametrize(("mime", "data"), [
    ("application/pdf", b"wrong"), ("image/png", b"%PDF-1.4"), ("text/plain", b"123"),
])
def test_unsupported_or_spoofed_uploads(mime, data):
    with pytest.raises(Problem) as caught:
        check_signature(mime, data)
    assert caught.value.status == 415


def test_ocr_tokenizes_original_decimal_unit_and_reference():
    [row] = lab_rows("Synthetic laboratory report\nHbA1c 6.1 % 4.0 - 5.6 H\n")
    assert (row.name, row.value, row.unit, row.reference, row.flag, row.source) == (
        "HbA1c", "6.1", "%", "4.0 - 5.6", "H", "HbA1c 6.1 % 4.0 - 5.6 H",
    )


def test_external_extraction_accepts_only_allowlisted_grounded_rows(monkeypatch):
    page = "Patient 18 mg/dL\nHbA1c 6.1 % 4.0 - 5.6 H\nAn Unknown Test 12 mg/dL\n"
    [legitimate] = lab_rows(page.splitlines()[1])
    fabricated = legitimate.model_copy(update={"value": "61"})
    cfg = Settings(_env_file=None, database_url="unused", signing_key="test-" * 8,
                   encryption_key=Fernet.generate_key().decode(), openai_key="test", extraction_model="fixture")

    encode = json.dumps

    def provider(url, *, headers, json, timeout):
        assert json["messages"][1]["content"] == page.splitlines()[1]
        content = {"findings": [fabricated.model_dump(), legitimate.model_dump()]}
        return httpx.Response(200, json={"choices": [{"message": {"content": encode(content)}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr("medimatch.media.httpx.post", provider)
    assert redacted_rows(page) == legitimate.source
    assert model_lab_rows(cfg, page) == [legitimate]


@pytest.mark.parametrize(("last", "expected"), [("59.9", None), ("60.1", 413)])
def test_browser_webm_without_duration(monkeypatch, last, expected):
    replies = iter([b"N/A", json.dumps({"packets": [{"pts_time": "0"}, {"pts_time": last}]}).encode()])
    monkeypatch.setattr("medimatch.media.local_command", lambda *_args: next(replies))
    if expected is None:
        check_audio_duration(bytes.fromhex("1a45dfa3"), "webm")
    else:
        with pytest.raises(Problem) as caught:
            check_audio_duration(bytes.fromhex("1a45dfa3"), "webm")
        assert caught.value.status == expected
