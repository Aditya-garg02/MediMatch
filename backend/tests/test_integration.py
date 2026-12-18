from base64 import b32decode
from io import BytesIO
import os
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from httpx import Cookies
import psycopg
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest

from medimatch import auth
from medimatch.assessments import DEMO_COLD_TEXT
from medimatch.core import Settings, now
from medimatch.main import create_app
from medimatch.migrate import MIGRATIONS, apply_migrations
from medimatch.worker import tick


pytestmark = pytest.mark.integration
BASE = "/api/v1"
ORIGIN = {"Origin": "https://testserver"}


@pytest.fixture(scope="module")
def database_url():
    dsn = os.getenv("MM_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set MM_TEST_DATABASE_URL to an isolated, empty PostGIS test database.")
    with psycopg.connect(dsn, autocommit=True, prepare_threshold=None) as connection:
        occupied = connection.execute(
            """SELECT EXISTS (SELECT 1 FROM pg_tables
               WHERE schemaname='public' AND tablename<>'spatial_ref_sys')""",
        ).fetchone()[0]
        if occupied:
            pytest.fail("The integration database is not empty. Use a fresh PostGIS test database.")
    assert apply_migrations(dsn) == list(MIGRATIONS)
    assert apply_migrations(dsn) == []
    return dsn


@pytest.fixture
def api(database_url, tmp_path, monkeypatch):
    settings = Settings(_env_file=None, database_url=database_url, database_pool_size=1,
                        signing_key="synthetic-regression-key-do-not-reuse", encryption_key=Fernet.generate_key().decode(),
                        local_storage=tmp_path, origin=ORIGIN["Origin"], google_places_key=None, s3_bucket=None,
                        openai_key=None, clinical_rules_file=None, synthetic_only=True, secure_cookies=True)
    app = create_app(settings)
    mailbox = {}
    monkeypatch.setattr(auth, "send_otp", lambda _svc, email, code: mailbox.update({email: code}))
    with TestClient(app, base_url=ORIGIN["Origin"]) as client:
        yield client, app, mailbox


def checked(response, status):
    assert response.status_code == status, (response.request.url.path, response.status_code, response.text[:400])
    return response.json() if response.content else None


def test_public_demo_allows_only_directory_and_fixed_examples(database_url, tmp_path):
    settings = Settings(_env_file=None, database_url=database_url, database_pool_size=1,
                        signing_key="synthetic-public-demo-regression-key", encryption_key=Fernet.generate_key().decode(),
                        local_storage=tmp_path, synthetic_only=True, public_demo=True)
    with TestClient(create_app(settings)) as client:
        checked(client.get(BASE + "/health"), 204)
        checked(client.get(BASE + "/directory/specialties"), 200)
        for scenario, specialty in (("report", "endocrinology"), ("symptoms", "primary-care")):
            result = checked(client.get(BASE + f"/demo/examples/{scenario}"), 200)
            assert result["syntheticExample"] is True and result["specialty"]["code"] == specialty
        checked(client.post(BASE + "/reports", files={"file": ("test.pdf", b"private-fake-report")}), 403)
        checked(client.post(BASE + "/auth/otp/challenges", json={"email": "test@example.test"}), 403)
        checked(client.post(BASE + "/assessments", json={"symptoms": {"text": "made-up personal input"}}), 403)
        checked(client.get(BASE + "/me"), 403)


def sign_in(client, mailbox):
    address = f"{uuid4().hex}@example.test"
    reply = checked(client.post(BASE + "/auth/otp/challenges", headers=ORIGIN, json={"email": address}), 202)
    credentials = {"challengeId": reply["challengeId"], "code": mailbox[address]}
    member = checked(client.post(BASE + "/auth/otp/sessions", headers=ORIGIN, json=credentials), 200)
    return member, credentials


def write_headers(client, **headers):
    return {**ORIGIN, "X-CSRF-Token": client.cookies[auth.CSRF], **headers}


def opt_in(client, purpose):
    notice = checked(client.get(BASE + "/privacy/notice"), 200)
    checked(client.put(BASE + f"/me/consents/{purpose}", headers=write_headers(client),
                       json={"noticeVersion": notice["version"], "granted": True}), 200)


def screen(client, **updates):
    answers = {name: "no" for name in ("chestPain", "strokeSigns", "severeBleeding", "selfHarm")}
    answers.update(updates)
    return checked(client.post(BASE + "/intake/safety-screen", headers=write_headers(client),
                               json={"locale": "en-IN", "answers": answers}), 200)


def sample_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 14 Tf 72 700 Td (HbA1c 6.1 % 4.0 - 5.6 H) Tj 0 -25 Td (Synthetic laboratory report) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_otp_is_single_use_and_consent_requires_csrf(api):
    client, _, mailbox = api
    _, credentials = sign_in(client, mailbox)
    checked(client.post(BASE + "/auth/otp/sessions", headers=ORIGIN, json=credentials), 401)
    checked(client.get(BASE + "/admin/doctors"), 403)
    denied = checked(client.put(BASE + "/me/consents/history", headers=ORIGIN,
                                json={"noticeVersion": "2026-11-21", "granted": True}), 403)
    assert denied["code"] == "csrf_invalid"


def test_refresh_replay_invalidates_the_new_session(api):
    client, _, mailbox = api
    sign_in(client, mailbox)
    original = Cookies(client.cookies)
    endpoint = BASE + "/auth/sessions/current"
    checked(client.post(endpoint, headers=write_headers(client)), 200)
    renewed = Cookies(client.cookies)
    assert original[auth.REFRESH] != renewed[auth.REFRESH]
    client.cookies.clear()
    client.cookies.update(original)
    checked(client.post(endpoint, headers=write_headers(client)), 401)
    client.cookies.clear()
    client.cookies.update(renewed)
    checked(client.get(BASE + "/me"), 401)


def test_emergency_preempts_unconfirmed_answers_and_idempotency(api):
    client, app, mailbox = api
    member, _ = sign_in(client, mailbox)
    uncertain = screen(client, strokeSigns="unsure")
    urgent = screen(client, chestPain="yes", strokeSigns="unsure")
    assert uncertain["outcome"] == "clarify" and "screenToken" not in uncertain
    assert urgent["outcome"] == "emergency" and urgent["action"]["callUri"] == "tel:112"
    assert urgent["action"]["warningSigns"] == ["chestPain"]
    key = str(uuid4())
    destination = BASE + "/assessments"

    def assess(text, receipt):
        return client.post(destination, headers=write_headers(client, **{"Idempotency-Key": key}), json={
            "inputKind": "symptoms", "locale": "en-IN", "screenToken": receipt,
            "symptoms": {"text": text, "source": "typed"},
        })

    first = assess("My speech is slurred now.", "expired-or-invalid-screen-receipt")
    first_result = checked(first, 201)
    assert first_result["outcome"] == "emergency"
    assert first_result["action"]["warningSigns"] == ["strokeSigns"]
    assert "Location" not in first.headers and first.headers["cache-control"] == "no-store"
    opt_in(client, "intake_processing")
    saved = checked(assess("I have a chronic knee issue.", screen(client)["screenToken"]), 201)
    assert saved["outcome"] == "insufficient"
    repeat = checked(assess("I have chest pain and no fever.", "expired-or-invalid-screen-receipt"), 201)
    assert repeat["outcome"] == "emergency" and "suggestions" not in repeat
    checked(client.get(destination + "/" + repeat["assessmentId"]), 404)
    with app.state.services.transaction() as connection:
        rows = connection.execute("SELECT outcome FROM assessments WHERE user_id=%s", (member["id"],)).fetchall()
    assert rows == [{"outcome": "insufficient"}]


def test_mild_synthetic_example_persists_draft_condition_suggestions(api):
    client, _, mailbox = api
    sign_in(client, mailbox)
    opt_in(client, "intake_processing")
    destination = BASE + "/assessments"
    reply = checked(client.post(destination, headers=write_headers(client, **{"Idempotency-Key": str(uuid4())}), json={
        "inputKind": "symptoms", "locale": "en-IN", "screenToken": screen(client)["screenToken"],
        "symptoms": {"text": DEMO_COLD_TEXT, "source": "typed"},
    }), 201)
    assert reply["syntheticExample"] is True
    assert reply["specialty"]["code"] == "primary-care"
    assert [result["name"] for result in reply["suggestions"]] == ["Common cold", "Allergic rhinitis"]
    assert checked(client.get(destination + "/" + reply["assessmentId"]), 200) == reply


def test_real_assessment_quick_result_stream_and_autocomplete(api, monkeypatch):
    client, app, mailbox = api
    monkeypatch.setattr(app.state.services.settings, "synthetic_only", False)
    sign_in(client, mailbox)
    opt_in(client, "intake_processing")
    reply = checked(client.post(BASE + "/assessments", headers=write_headers(client, **{"Idempotency-Key": str(uuid4())}), json={
        "inputKind": "symptoms", "locale": "en-IN", "screenToken": screen(client)["screenToken"],
        "symptoms": {"text": "Burning urination", "source": "typed"},
    }), 201)
    assert reply["outcome"] == "suggestions" and reply["specialty"]["code"] == "urology"
    assert "syntheticExample" not in reply
    assert reply["latencyMs"] < 2000
    detail = client.post(BASE + "/assessments/" + reply["assessmentId"] + "/details", headers=write_headers(client))
    assert detail.status_code == 200 and detail.headers["content-type"].startswith("text/event-stream")
    assert '"section": "complete"' in detail.text
    assert "dysuria" in checked(client.get(BASE + "/symptoms/autocomplete", params={"q": "jalan"}), 200)["items"]


def test_private_report_lifecycle_and_cross_account_isolation(api):
    client, app, mailbox = api
    sign_in(client, mailbox)
    opt_in(client, "intake_processing")
    opt_in(client, "history")
    receipt = screen(client)["screenToken"]
    denied = client.post(BASE + "/intake/transcriptions", headers=write_headers(client),
                         files={"file": ("synthetic.wav", b"fixture", "audio/wav")},
                         data={"screenToken": receipt, "locale": "en-IN"})
    assert checked(denied, 403)["code"] == "consent_required"
    key = str(uuid4())
    pdf = sample_pdf()
    headers = write_headers(client, **{"Idempotency-Key": key})

    def submit(data):
        return client.post(BASE + "/reports", headers=headers,
                           files={"file": ("synthetic.pdf", data, "application/pdf")},
                           data={"kind": "lab_report", "screenToken": receipt})

    checked(submit(b"not a PDF"), 415)
    uploaded = checked(submit(pdf), 202)
    assert checked(submit(pdf), 202)["id"] == uploaded["id"]
    checked(submit(pdf + b"\n"), 409)
    endpoint = BASE + "/reports/" + uploaded["id"]
    checked(client.get(endpoint + "/original"), 409)
    assert tick(app.state.services, app.state.store)
    report = checked(client.get(endpoint), 200)
    assert report["status"] == "needs_review"
    download = client.get(endpoint + "/original")
    assert download.status_code == 200 and download.content == pdf and download.headers["cache-control"] == "no-store"
    assert (app.state.store.directory / uploaded["id"]).read_bytes() != pdf
    rows = checked(client.get(endpoint + "/observations"), 200)
    [record] = rows["items"]
    assert record["rawValue"] == "6.1" and record["sourcePage"] == 1
    correction = {"revision": rows["revision"], "items": [{"id": record["id"], "action": "correct", "values": {
        "testName": "HbA1c", "rawValue": "6.1", "rawUnit": "%", "referenceText": "4.0 - 5.6",
        "rawAbnormalFlag": "H", "observedOn": "2026-01-04",
    }}]}
    ready = checked(client.put(endpoint + "/observations", headers=write_headers(client), json=correction), 200)
    checked(client.put(endpoint + "/observations", headers=write_headers(client), json=correction), 409)
    result = checked(client.post(BASE + "/assessments", headers=write_headers(client, **{"Idempotency-Key": str(uuid4())}),
                                 json={"inputKind": "report", "screenToken": receipt, "locale": "en-IN",
                                       "reportId": uploaded["id"], "reportRevision": ready["revision"]}), 201)
    assert result["outcome"] == "suggestions"
    [point] = checked(client.get(BASE + "/me/trends"), 200)["series"][0]["points"]
    assert (point["date"], point["value"]) == ("2026-01-04", "6.1")
    owner = Cookies(client.cookies)
    client.cookies.clear()
    sign_in(client, mailbox)
    for resource in (endpoint, endpoint + "/original", endpoint + "/observations", BASE + "/assessments/" + result["assessmentId"]):
        checked(client.get(resource), 404)
    client.cookies.clear()
    client.cookies.update(owner)
    checked(client.delete(endpoint, headers=write_headers(client)), 204)
    checked(client.get(BASE + "/assessments/" + result["assessmentId"]), 404)
    assert tick(app.state.services, app.state.store)
    assert not (app.state.store.directory / uploaded["id"]).exists()
    checked(client.delete(BASE + "/me", headers=write_headers(client)), 202)
    checked(client.get(BASE + "/me"), 401)


def test_locality_search_matches_city_with_or_without_spaces(api):
    client, app, _ = api
    with app.state.services.transaction() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO directory_localities (code,name,state,pin_code,location)
               VALUES (%s,%s,%s,%s,ST_SetSRID(ST_MakePoint(77,30),4326))""",
            [
                ("city-spelling", "Yamuna Nagar", "Haryana", None),
                ("haryana-post", "Yamunanagar H.O", "Haryana", "135001"),
                ("other-state", "Yamunanagar", "Maharashtra", "411044"),
            ],
        )
    for spelling in ("Yamunanagar", "Yamuna Nagar"):
        results = checked(client.get(BASE + "/directory/localities", params={"q": spelling}), 200)
        assert results["items"][0]["lookupId"] == "city-spelling"
        assert results["items"][0]["stateOrUnionTerritory"] == "Haryana"
    for spelling in ("411044", "411 044", "Yamunanagar, Maharashtra", "411044, Maharashtra, India"):
        results = checked(client.get(BASE + "/directory/localities", params={"q": spelling}), 200)
        assert [item["lookupId"] for item in results["items"]] == ["other-state"]
    results = checked(client.get(BASE + "/directory/localities", params={"q": "411044, Haryana"}), 200)
    assert results["items"] == []


def test_nearby_and_national_search_use_separate_criteria(api):
    client, app, _ = api
    with app.state.services.transaction() as connection:
        for name, longitude in (("Synthetic Nearby Clinic", 77.6), ("Synthetic Distant Clinic", 79.6)):
            connection.execute(
                """INSERT INTO hospitals (kind,display_name,location,timezone,is_published)
                   VALUES ('clinic',%s,ST_SetSRID(ST_MakePoint(%s,12.97),4326),'Asia/Kolkata',true)""",
                (name, longitude),
            )
    query = {"center": {"kind": "coordinate", "coordinates": {"latitude": 12.97, "longitude": 77.6}},
             "radiusKm": 10}
    results = checked(client.post(BASE + "/directory/search", json=query), 200)
    assert [item["name"] for item in results["items"]] == ["Synthetic Nearby Clinic"]
    national = checked(client.get(BASE + "/directory/specialist-centers", params={"need": "heart-surgery"}), 200)
    assert national["scope"] == "IN"
    hospitals = national["items"]
    assert {"aiims-ct-new-delhi", "sctimst-cardio", "pgimer-chandigarh"} <= {item["id"] for item in hospitals}
    assert national["ordering"] == "specialty_focus_then_source"
    assert hospitals[0]["id"] == "sctimst-cardio"
    assert all("cardiothoracic-surgery" in item["specialtyCodes"] for item in hospitals)
    checked(client.get(BASE + "/directory/specialist-centers?need=heart-surgery&specialtyCode=cardiology"), 422)


def test_specialty_suggestions_and_evidence_across_india(api):
    client, _, _ = api
    path = BASE + "/directory/care-needs"
    specialties = checked(client.get(BASE + "/directory/specialties"), 200)
    needs = checked(client.get(path), 200)["items"]
    assert {item["code"] for item in specialties} <= {item["code"] for item in needs}
    for term, expected in (("skin doctor", "dermatology"), ("dermato", "dermatology"),
                           ("urologists", "urology"), ("kidney stone centres", "urology"),
                           ("children", "paediatrics"), ("thyroid", "endocrinology")):
        assert expected in {item["code"] for item in checked(client.get(path, params={"q": term}), 200)["items"]}
    assert checked(client.get(path, params={"q": "notaclinicalspecialty"}), 200)["items"] == []
    path = BASE + "/directory/specialist-centers"
    for specialty in specialties:
        code = specialty["code"]
        centers = checked(client.get(path, params={"need": code, "listingType": "hospital"}), 200)["items"]
        assert all(item["specialtyCodes"] == [code] and item["evidence"] for item in centers)
        if code not in {"physiotherapy", "diabetology"}:
            assert centers
    direct = checked(client.get(path, params={"specialtyCode": "urology", "listingType": "hospital"}), 200)["items"]
    positions = {item["id"]: index for index, item in enumerate(direct)}
    assert positions["jipmer-puducherry"] < positions["yashoda-medicity-indirapuram"]
    assert positions["panipat-kidney-hospital"] < positions["yashoda-medicity-indirapuram"]
    skin = checked(client.get(path, params={"need": "dermatology", "listingType": "hospital"}), 200)["items"]
    assert skin[0]["id"] == "kem-mumbai-dermatology"
    campus = next(item for item in direct if item["id"] == "yashoda-medicity-indirapuram")
    assert "201014" in campus["address"] and "medicity" in campus["evidence"][0]["url"]
    assert checked(client.get(path, params={"need": "dermatology", "listingType": "doctor"}), 200)["items"] == []
    checked(client.get(path, params={"need": "made-up-need"}), 422)


def test_national_filters_and_open_map_campus(api):
    client, app, _ = api
    svc = app.state.services
    with svc.transaction() as conn:
        facility = conn.execute(
            """INSERT INTO hospitals (kind,display_name,location,timezone,is_published)
               VALUES ('hospital','Test catalog map campus',
                       ST_SetSRID(ST_MakePoint(79.7978,11.9541),4326),'Asia/Kolkata',true)
               RETURNING id"""
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO facility_sources (hospital_id,source,external_id,source_url,last_seen_at)
               VALUES (%s,'osm','node/6908065227','https://www.openstreetmap.org/node/6908065227',now())""",
            (facility,),
        )
    route = BASE + "/directory/specialist-centers"
    params = {"specialtyCode": "urology", "listingType": "hospital"}
    accredited = checked(client.get(route, params={**params, "state": "Kerala", "nabhOnly": True,
                                                     "emergencyOnly": True, "city": "alappuzha"}), 200)
    assert [x["id"] for x in accredited["items"]] == ["sahrudaya-alappuzha"]
    assert accredited["items"][0]["nabhValidThrough"] == "2030-08-19"
    pmjay = checked(client.get(route, params={**params, "pinCode": "751019", "pmjayOnly": True}), 200)
    assert [x["id"] for x in pmjay["items"]] == ["aiims-bhubaneswar"]
    transplant = checked(client.get(route, params={"need": "kidney-transplant", "pinCode": "605006"}), 200)
    assert [x["id"] for x in transplant["items"]] == ["jipmer-puducherry"]
    assert transplant["items"][0]["coordinates"]["latitude"] == 11.9541
    checked(client.get(route, params={**params, "pinCode": "555"}), 422)
    nearby = checked(client.post(BASE + "/directory/search", json={
        "center": {"kind": "coordinate", "coordinates": {"latitude": 11.9541, "longitude": 79.7978}},
        "radiusKm": 1, "listingType": "hospital", "filters": {"specialtyCode": "urology"},
    }), 200)
    assert [x["name"] for x in nearby["items"]] == ["Test catalog map campus"]


def test_panipat_urology_includes_official_hospital_and_area_only_kidney_hospital(api):
    client, app, _ = api
    with app.state.services.transaction() as conn:
        facility = conn.execute(
            """INSERT INTO hospitals (kind,display_name,location,timezone,source_url,checked_at,is_published)
               VALUES ('hospital','Dr Prem Hospital',
                       ST_SetSRID(ST_MakePoint(76.9662988,29.3986264),4326),
                       'Asia/Kolkata','https://www.openstreetmap.org/node/7007232842',now(),true)
               RETURNING id"""
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO facility_sources (hospital_id,source,external_id,source_url,last_seen_at)
               VALUES (%s,'osm','node/7007232842',
                       'https://www.openstreetmap.org/node/7007232842',now())""",
            (facility,),
        )
    nearby = checked(client.post(BASE + "/directory/search", json={
        "center": {"kind": "coordinate", "coordinates": {"latitude": 29.3909, "longitude": 76.9635}},
        "radiusKm": 10, "listingType": "hospital", "filters": {"specialtyCode": "urology"},
    }), 200)
    names = {item["name"] for item in nearby["items"]}
    assert {"Dr Prem Hospital", "The Kidney Hospital"} <= names
    kidney = next(item for item in nearby["items"] if item["name"] == "The Kidney Hospital")
    assert kidney["coordinates"] is None and kidney["locationPrecision"] == "area"
    assert kidney["distanceKm"] is None and kidney["source"] == "official"
    prem = next(item for item in nearby["items"] if item["name"] == "Dr Prem Hospital")
    assert prem["phone"] == "+91 82953 00191"
    assert prem["careTeam"][0]["name"] == "Dr Anurag Mishra"
    assert next(tag for tag in prem["specialties"] if tag["code"] == "urology")["evidence"]["source"] == "official"
    detail = checked(client.get(BASE + "/directory/listings/" + kidney["id"]), 200)
    assert detail["listing"]["name"] == "The Kidney Hospital"
    national = checked(client.get(BASE + "/directory/specialist-centers",
                                  params={"specialtyCode": "urology", "city": "Panipat"}), 200)
    assert {"The Kidney Hospital", "Dr Prem Hospital"} <= {item["name"] for item in national["items"]}
    assert all("areaLocation" not in item for item in national["items"])


def test_full_osm_projected_contacts_are_visible_and_sourced(api):
    from psycopg.types.json import Jsonb

    from medimatch.etl.osm_full import STAGE, STAGE_INSERT, feature_record, update_venues

    client, app, _ = api
    feature = feature_record({"properties": {"@id": 99123456789, "@type": "node", "amenity": "clinic",
                                           "name": "Synthetic directory contact clinic", "website": "https://example.test",
                                           "contact:phone": "+91 98765 43210", "opening_hours": "24/7",
                                           "healthcare:speciality": "urology"},
                              "geometry": {"type": "Point", "coordinates": [77.12, 29.41]}})
    with app.state.services.transaction() as conn:
        conn.execute(STAGE)
        conn.execute(STAGE_INSERT, (now(), Jsonb([feature])))
        assert update_venues(conn, now()) == 1
    listing = checked(client.get(BASE + f"/directory/listings/f:{feature['venue_id']}"), 200)["listing"]
    assert listing["phone"] == "+91 98765 43210"
    assert listing["website"] == "https://example.test"
    assert listing["hours"]["openNow"] is True
    for field in ("phone", "website", "hours"):
        assert listing["fieldSources"][field]["url"].endswith("node/99123456789")
    assert listing["specialties"][0]["code"] == "urology"
    assert listing["specialties"][0]["inferred"] is False


def test_national_doctor_requires_admin_mfa_and_credential_review(api):
    client, app, mailbox = api
    health_endpoint = BASE + "/health/config"
    checked(client.get(health_endpoint), 401)
    member, _ = sign_in(client, mailbox)
    checked(client.get(health_endpoint), 403)
    svc = app.state.services
    seed = "JBSWY3DPEHPK3PXP"
    with svc.transaction() as conn:
        conn.execute("UPDATE users SET role='directory_admin' WHERE id=%s", (member["id"],))
        conn.execute("INSERT INTO admin_totp (user_id,secret_ciphertext) VALUES (%s,%s)", (member["id"], svc.encrypt(seed)))
        facility = conn.execute(
            """INSERT INTO hospitals (kind,display_name,location,timezone,is_published)
               VALUES ('clinic','Synthetic Verified Practice',ST_SetSRID(ST_MakePoint(80.27,13.08),4326),'Asia/Kolkata',true)
               RETURNING id""",
        ).fetchone()["id"]
    checked(client.get(BASE + "/admin/doctors"), 403)
    checked(client.get(health_endpoint), 403)
    code = auth.totp(b32decode(seed), int(now().timestamp()) // 30)
    checked(client.post(BASE + "/auth/admin/mfa", headers=write_headers(client), json={"code": code}), 200)
    response = client.get(health_endpoint)
    statuses = checked(response, 200)
    assert response.headers["cache-control"] == "no-store"
    assert statuses["PostgreSQL URL"] == "SET"
    assert statuses["OpenStreetMap fallback"] == "SET"
    assert statuses["Google Places server key"] == "MISSING"
    assert set(statuses.values()) <= {"SET", "MISSING", "INVALID"}
    assert svc.settings.signing_key.get_secret_value() not in response.text
    endpoint = BASE + "/admin/doctors"
    public = BASE + "/directory/specialist-centers?need=cancer-care&listingType=doctor"
    profile = {
        "name": "Synthetic Specialist", "specialtyCodes": ["oncology"], "yearsExperience": None,
        "experienceAsOf": None, "gender": None, "languages": ["English"],
        "profileSourceUrl": "https://example.test/physician", "published": True,
        "practices": [{"facilityId": str(facility), "consultationFee": None, "phone": None,
                       "sourceUrl": "https://example.test/affiliation"}],
        "credentials": [{"council": "Synthetic Council", "registrationNumber": "FIXTURE-001",
                         "qualifications": ["Demo only"], "sourceUrl": "https://example.test/registration"}],
    }
    header = write_headers(client, **{"Idempotency-Key": str(uuid4())})
    checked(client.post(endpoint, headers=header, json=profile), 409)
    draft = client.post(endpoint, headers=header, json={**profile, "published": False})
    doctor = checked(draft, 201)
    assert checked(client.get(public), 200)["items"] == []
    item = endpoint + "/" + doctor["id"]
    reviewed = client.post(item + "/credential-review", headers=write_headers(client, **{"If-Match": draft.headers["etag"]}),
                          json={"council": "Synthetic Council", "registrationNumber": "FIXTURE-001",
                                "decision": "verified", "evidenceUrl": "https://example.test/registration"})
    checked(reviewed, 200)
    checked(client.put(item, headers=write_headers(client, **{"If-Match": draft.headers["etag"]}), json=profile), 412)
    checked(client.put(item, headers=write_headers(client, **{"If-Match": reviewed.headers["etag"]}), json=profile), 200)
    [listing] = checked(client.get(public), 200)["items"]
    assert listing["name"] == "Synthetic Specialist" and listing["credentials"][0]["status"] == "verified"
