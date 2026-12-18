import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from medimatch.directory import Coordinate, Filters, Search, dedupe_live, distance, explain_listing, meets, nearby_google, ranking_score, sort_entries
from medimatch.etl.normalize import facility_rows, postal_rows
from medimatch.etl.publish import facility_record
from medimatch.etl.snapshot import Snapshot, SnapshotSource, load_manifest


@pytest.mark.parametrize("radius", [0, 51, -1, 8.5])
def test_radius_rejects_invalid_values(radius):
    with pytest.raises(ValidationError):
        Search.model_validate({"center": {"kind": "locality", "lookupId": "public-location"}, "radiusKm": radius})


def test_distance_and_missing_filter_and_sort_semantics():
    origin = Coordinate(latitude=28.61, longitude=77.21)
    assert distance(origin, 28.61, 77.21) == 0
    assert 10 < distance(origin, 28.71, 77.21) < 12
    entries = [
        {"id": "unknown", "distanceKm": 2, "rating": None, "hours": None, "specialties": []},
        {"id": "known", "distanceKm": 7, "rating": {"score": 4.8}, "hours": {"openNow": True}, "specialties": []},
    ]
    assert [item["id"] for item in sort_entries(entries, "rating")] == ["known", "unknown"]
    assert [item["id"] for item in entries if meets(item, Filters(openNow=True, minRating=4))] == ["known"]


def test_places_outage_has_an_explicit_fallback_status(monkeypatch):
    import httpx
    from pydantic import SecretStr

    def failed(*args, **kwargs):
        raise httpx.ReadTimeout("fixture")

    monkeypatch.setattr("medimatch.directory.httpx.post", failed)
    service = SimpleNamespace(settings=SimpleNamespace(google_places_key=SecretStr("fixture")))
    data, provider = nearby_google(service, Coordinate(latitude=28.61, longitude=77.21), 10, "all")
    assert data == []
    assert provider["status"] == "unavailable"


def test_live_specialty_search_is_labeled_as_unverified(monkeypatch):
    from pydantic import SecretStr

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"places": [{"id": "source-id", "displayName": {"text": "Example Hospital"},
                                "location": {"latitude": 28.61, "longitude": 77.21},
                                "types": ["hospital"]}]}

    def respond(url, **kwargs):
        assert url.endswith("/places:searchText")
        assert "cardiology" in kwargs["json"]["textQuery"]
        return Response()

    monkeypatch.setattr("medimatch.directory.httpx.post", respond)
    svc = SimpleNamespace(settings=SimpleNamespace(google_places_key=SecretStr("fixture")))
    places, status = nearby_google(svc, Coordinate(latitude=28.61, longitude=77.21), 10, "hospital", "cardiology")
    assert status["status"] == "live"
    assert len(places) == 1
    assert places[0]["specialties"] == []
    assert meets(places[0], Filters(specialtyCode="cardiology"))
    assert "confirm the department" in " ".join(explain_listing(places[0], "cardiology")["whyShown"])


def test_recommendation_prefers_sourced_specialty_and_dedupes_same_campus():
    local = {"id": "f:1", "kind": "hospital", "name": "Sample Heart Hospital",
             "coordinates": {"latitude": 28.61, "longitude": 77.21}, "distanceKm": 2,
             "source": "osm", "specialties": [{"code": "cardiology", "name": "Cardiology"}],
             "rating": None, "hours": None, "verifiedOn": "2026-11-01"}
    live = {**local, "id": "g:1", "name": "Sample Heart Hospital", "source": "google_places",
            "specialties": [], "searchMatch": "cardiology"}
    distant = {**local, "id": "f:2", "name": "Distant Hospital", "distanceKm": 20,
               "specialties": []}
    assert [item["id"] for item in dedupe_live([local], [live], "cardiology")] == ["f:1"]
    assert ranking_score(local, "cardiology") > ranking_score(live, "cardiology")
    assert sort_entries([distant, local], "recommended", "cardiology")[0]["id"] == "f:1"


def test_osm_uses_aliases_without_merging_other_facilities(tmp_path):
    def node(identifier, name, lat, amenity="hospital"):
        return {"type": "Feature",
                "properties": {"id": identifier, "name": name, "amenity": amenity,
                               "adm0_pcode": "IND", "adm1_name": "Delhi", "addr_full": "Fixture address"},
                "geometry": {"type": "Point", "coordinates": [77.2, lat]}}

    data = {"type": "FeatureCollection", "features": [
        node("node/100", "Distinct Example Hospital", 28.6),
        node("node/102", "Distinct Example Hospital", 28.60005),
        node("node/103", "Distinct Example Hospital", 28.7),
        node("node/104", "Shop Fixture", 28.6, "pharmacy"),
    ]}
    archive = tmp_path / "fixture.zip"
    with ZipFile(archive, "w") as compressed:
        compressed.writestr("health_facilities.geojson", json.dumps(data))
    items, stats = facility_rows(archive, {"IN.07": "Delhi"})
    assert stats["accepted"] == 2 and stats["accepted_source_ids"] == 3
    assert {item.external_id: item.canonical_id for item in items}["node/102"] == "node/100"


def test_osm_phone_is_preserved_only_when_source_value_is_valid(tmp_path):
    features = []
    for identifier, phone in [(100, "+91 12345 67890"), (101, "call this clinic")]:
        features.append({"type": "Feature", "properties": {
            "id": f"node/{identifier}", "name": f"Example Clinic {identifier}",
            "amenity": "clinic", "adm0_pcode": "IND", "adm1_name": "Delhi", "phone": phone,
        }, "geometry": {"type": "Point", "coordinates": [77.2, 28.6 + identifier / 1000]}})
    archive = tmp_path / "phones.zip"
    with ZipFile(archive, "w") as compressed:
        compressed.writestr("health_facilities.geojson", json.dumps({"type": "FeatureCollection", "features": features}))
    rows, _ = facility_rows(archive, {"IN.07": "Delhi"})
    assert facility_record(vars(rows[0]))["phone"] == "+91 12345 67890"
    assert facility_record(vars(rows[1]))["phone"] is None


def test_legacy_ladakh_pin_keeps_its_coordinates(tmp_path):
    archive = tmp_path / "pins.zip"
    with ZipFile(archive, "w") as compressed:
        compressed.writestr("IN.txt", "IN\t194101\tLeh\tJammu & Kashmir\t12\tLeh\t\t\t\t34.16\t77.58\t4\n")
    [record], stats = postal_rows(archive, {"IN.12": "Jammu and Kashmir", "IN.41": "Ladakh"})
    assert (record.pin, record.state, record.lat, record.lon) == ("194101", "Ladakh", 34.16, 77.58)
    assert stats["unique_pins"] == 1


def test_tampered_export_fails_before_database_access(tmp_path):
    from datetime import UTC, datetime
    from hashlib import sha256

    sources = []
    for source, filename, license_name in [
        ("osm", "osm-facilities.csv.gz", "ODbL-1.0"),
        ("geonames_localities", "geonames-localities.csv.gz", "CC-BY-4.0"),
        ("geonames_pins", "geonames-pins.csv.gz", "CC-BY-4.0"),
    ]:
        original = b"fixture"
        (tmp_path / filename).write_bytes(b"tampered" if source == "osm" else original)
        sources.append(SnapshotSource(source=source, license=license_name, url="https://example.test/",
                        source_as_of=None, source_checksum="a" * 64, file=filename,
                        file_checksum=sha256(original).hexdigest(), stats={}))
    manifest = Snapshot(version=1, collected_at=datetime.now(UTC), sources=sources)
    (tmp_path / "manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        load_manifest(tmp_path)
