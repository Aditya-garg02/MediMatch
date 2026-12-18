from cryptography.fernet import Fernet

from medimatch.core import Settings
from medimatch.doctor import config_status, live_status
from medimatch.etl.osm_full import feature_record, resolve_aliases


def test_doctor_rejects_invalid_key_and_does_not_leak_values(monkeypatch):
    directory_key = "malformed-fixture-value"
    settings = Settings(_env_file=None, database_url="postgresql://example.test/db", signing_key="short",
                        encryption_key=Fernet.generate_key().decode(), google_places_key=directory_key,
                        smtp_host="relay.example.test", smtp_starttls=False)
    monkeypatch.setattr("medimatch.doctor.postgis", lambda _: True)
    rows = config_status(settings)
    live_status(settings, rows, local_inbox=True, smtp_test_to=None, sample=None)
    assert rows["Google Places server key"] == "INVALID"
    assert rows["Session signing key"] == "INVALID"
    assert rows["SMTP test message"] == "INVALID"
    assert directory_key not in str(rows)


def example_osm_feature(**tags):
    return {"properties": {"@type": "node", "@id": 99123456781, "amenity": "clinic", "name:hi": "परीक्षण केंद्र",
                           "contact:phone": "+91 98765 43210; +91 98765 43211", "website": "https://example.test",
                           "opening_hours": "Mo-Sa 08:00-17:00", "healthcare:speciality": "urology",
                           "operator:type": "public", "wheelchair": "yes", **tags},
            "geometry": {"type": "Point", "coordinates": [77.12, 29.41]}}


def test_full_osm_preserves_tags_and_rejects_invalid_contacts():
    row = feature_record(example_osm_feature())
    assert row["name"] == "परीक्षण केंद्र"
    assert row["phone"] == "+91 98765 43210"
    assert row["website"] == "https://example.test"
    assert row["opening_hours"] == "Mo-Sa 08:00-17:00"
    assert row["specialties"] == ["urology"]
    assert row["raw_tags"]["name:hi"] == "परीक्षण केंद्र"
    assert row["raw_tags"]["operator:type"] == "public"
    assert row["raw_tags"]["wheelchair"] == "yes"
    row = feature_record(example_osm_feature(**{"amenity": "blood_donation", "contact:phone": "no", "website": "javascript:alert(1)"}))
    assert row["kind"] == "blood_donation"
    assert row["phone"] is None
    assert row["website"] is None


def test_duplicate_search_prefers_existing_ids_and_keeps_distant_facilities():
    row = {"external_id": "node/5", "venue_id": "existing", "kind": "clinic", "name": "Example Care Centre",
           "lat": 29.41, "lon": 77.12, "known": True}
    rows = [row,
            {**row, "external_id": "node/2", "venue_id": "new", "known": False, "lat": 29.4101},
            {**row, "external_id": "node/3", "venue_id": "distant", "known": False, "lat": 29.412},
            {**row, "external_id": "node/4", "venue_id": "other-kind", "known": False, "kind": "hospital"}]
    assert resolve_aliases(rows) == [("existing", "node/2")]
