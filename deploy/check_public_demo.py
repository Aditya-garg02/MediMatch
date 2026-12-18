"""Verify the public deployment without submitting any personal information."""

import argparse
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def check(origin: str) -> None:
    def request(path: str, expected: int = 200, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(origin + path, data=data, headers={"Content-Type": "application/json"} if data else {})
        try:
            with urlopen(req, timeout=45) as response:
                status, data = response.status, response.read()
        except HTTPError as error:
            status, data = error.code, error.read()
        assert status == expected, f"{path} returned {status}, expected {expected}"
        return data

    for attempt in range(5):
        try:
            request("/api/v1/health", 204)
            break
        except (AssertionError, URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(5)
    assert b"MediMatch" in request("/")
    for term in ("132103", "201014", "Yamunanagar"):
        items = json.loads(request(f"/api/v1/directory/localities?q={term}"))["items"]
        assert items, f"No location match for {term}"
        print(f"{term}: {len(items)} location matches")
    national = json.loads(request("/api/v1/directory/specialist-centers?specialtyCode=urology&city=Panipat"))
    names = {item["name"] for item in national["items"]}
    assert {"The Kidney Hospital", "Dr Prem Hospital"} <= names
    print(f"Panipat urology: {len(names)} sourced listings")
    nearby = json.loads(request("/api/v1/directory/search", body={
        "center": {"kind": "coordinate", "coordinates": {"latitude": 29.39095, "longitude": 76.9635}},
        "radiusKm": 15, "listingType": "all", "limit": 15,
    }))
    assert nearby["outcome"] == "matches" and nearby["items"]
    for scenario, specialty in (("report", "endocrinology"), ("symptoms", "primary-care")):
        result = json.loads(request(f"/api/v1/demo/examples/{scenario}"))
        assert result["syntheticExample"] and result["specialty"]["code"] == specialty
        print(f"{scenario}: synthetic assessment, {specialty}")
    request("/api/v1/auth/otp/challenges", 403, {"email": "portfolio@example.test"})
    request("/api/v1/reports", 403, {})
    request("/api/v1/assessments", 403, {})
    print("Public demo verified: web, directory, examples, and disabled private-data workflows.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", nargs="?", default="http://localhost:10000")
    check(parser.parse_args().origin.rstrip("/"))
