"""Exercise the loopback Compose demo using only generated data and a local test inbox."""

import argparse
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def loopback_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1") or parsed.username
            or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise argparse.ArgumentTypeError("Use a loopback HTTP origin, such as http://localhost:3000.")
    return value.rstrip("/")


class DemoClient:
    def __init__(self, web: str, mail: str):
        self.origin = web
        # Docker publishes IPv4 loopback here. Avoid the Windows IPv6 connection
        # fallback delay while preserving the configured browser Origin header.
        self.web = web.replace("http://localhost:", "http://127.0.0.1:")
        self.mail = mail.replace("http://localhost:", "http://127.0.0.1:")
        # Local browsers accept Secure cookies for localhost. Mirror that only for this
        # synthetic loopback test client. The app keeps Secure enabled.
        self.jar = CookieJar(DefaultCookiePolicy(secure_protocols=("http", "https")))
        self.client = build_opener(HTTPCookieProcessor(self.jar))

    def request(self, path, expected=200, method="GET", body=None, content_type="application/json",
                key=None, inbox=False):
        headers = {}
        if method not in ("GET", "HEAD"):
            headers["Origin"] = self.origin
            token = next((item.value for item in self.jar if item.name == "__Host-mm_csrf"), None)
            if token:
                headers["X-CSRF-Token"] = token
        if key:
            headers["Idempotency-Key"] = key
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8") if not isinstance(body, bytes) else body
            headers["Content-Type"] = content_type
        base = self.mail if inbox else self.web
        try:
            with self.client.open(Request(base + path, data=data, headers=headers, method=method), timeout=8) as reply:
                status, data = reply.status, reply.read()
        except HTTPError as error:
            status, data = error.code, error.read()
        if status != expected:
            code = ""
            try:
                code = json.loads(data).get("code", "")
            except (AttributeError, ValueError):
                pass
            raise RuntimeError(f"{method} {path} returned {status}, expected {expected}. {code}".strip())
        return data

    def api(self, path, expected=200, **options):
        body = self.request("/api/v1" + path, expected, **options)
        return json.loads(body) if body else None

    def otp(self, recipient: str) -> str:
        for _ in range(20):
            messages = json.loads(self.request("/api/v1/search?query=" + quote("to:" + recipient), inbox=True)).get("messages", [])
            for message in messages:
                if any(address.get("Address") == recipient for address in message.get("To", [])):
                    body = json.loads(self.request("/api/v1/message/" + message["ID"], inbox=True))
                    code = re.search(r"Your MediMatch code is (\d{6})", body.get("Text", ""))
                    if code:
                        return code[1]
            time.sleep(.5)
        raise RuntimeError("The local test inbox did not receive the OTP.")


def sample_pdf() -> bytes:
    stream = b"BT /F1 14 Tf 72 700 Td (HbA1c 6.1 % 4.0 - 5.6 H) Tj 0 -25 Td (Synthetic laboratory report) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, content in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode() + content + b"\nendobj\n")
    directory = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{directory}\n%%EOF\n".encode())
    return bytes(data)


def report_form(receipt):
    delimiter = "medimatch-" + uuid4().hex
    boundary = ("--" + delimiter + "\r\n").encode()
    parts = [boundary + f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
             for key, value in (("kind", "lab_report"), ("screenToken", receipt))]
    parts.append(boundary + b'Content-Disposition: form-data; name="file"; filename="synthetic.pdf"\r\n'
                 b"Content-Type: application/pdf\r\n\r\n" + sample_pdf() + b"\r\n")
    return b"".join(parts) + ("--" + delimiter + "--\r\n").encode(), "multipart/form-data; boundary=" + delimiter


def verify(client: DemoClient, expect_directory: bool):
    assert b"Welcome to MediMatch" in client.request("/")
    client.api("/health", 204)
    listing = client.api("/directory/specialist-centers?need=heart-surgery")
    assert listing["scope"] == "IN" and listing["items"]
    if expect_directory:
        assert client.api("/directory/localities?q=700001")["items"]
        nearby = client.api("/directory/search", method="POST", body={
            "center": {"kind": "coordinate", "coordinates": {"latitude": 22.5726, "longitude": 88.3639}},
            "radiusKm": 15,
        })
        assert nearby["outcome"] == "matches" and any(item["source"] == "osm" for item in nearby["items"])
    recipient = f"smoke-{uuid4().hex}@example.test"
    challenge = client.api("/auth/otp/challenges", 202, method="POST", body={"email": recipient})
    client.api("/auth/otp/sessions", method="POST", body={"challengeId": challenge["challengeId"], "code": client.otp(recipient)})
    try:
        assert client.api("/me")["email"] == recipient
        notice = client.api("/privacy/notice")["version"]
        client.api("/me/consents/intake_processing", method="PUT", body={"noticeVersion": notice, "granted": True})
        screening = {key: "no" for key in ("chestPain", "strokeSigns", "severeBleeding", "selfHarm")}
        emergency = client.api("/intake/safety-screen", method="POST", body={
            "locale": "en-IN", "answers": {**screening, "chestPain": "yes"},
        })
        assert emergency["outcome"] == "emergency" and "screenToken" not in emergency
        receipt = client.api("/intake/safety-screen", method="POST", body={"locale": "en-IN", "answers": screening})["screenToken"]
        timings = []
        for text, specialty in (("Burning urination","urology"), ("blurred vision","ophthalmology"),
                                ("back pain","orthopaedics"), ("skin rash","dermatology"),
                                ("पेशाब में जलन","urology")):
            started = time.perf_counter()
            quick = client.api("/assessments", 201, method="POST", key=str(uuid4()), body={
                "inputKind": "symptoms", "screenToken": receipt, "locale": "en-IN",
                "symptoms": {"text": text, "source": "typed"},
            })
            elapsed = round(1000 * (time.perf_counter()-started), 2)
            assert quick["outcome"] == "suggestions" and quick["specialty"]["code"] == specialty
            timings.append({"input": text, "specialty": specialty, "httpLatencyMs": elapsed})
        details = client.request("/api/v1/assessments/" + quick["assessmentId"] + "/details", method="POST")
        assert b'"section": "complete"' in details
        print(json.dumps({"realModeAssessmentChecks": timings}, ensure_ascii=True))
        body, content_type = report_form(receipt)
        report = client.api("/reports", 202, method="POST", key=str(uuid4()), body=body, content_type=content_type)
        endpoint = f"/reports/{report['id']}"
        for _ in range(30):
            report = client.api(endpoint)
            if report["status"] == "failed":
                raise RuntimeError("The worker did not process the synthetic PDF.")
            if report["status"] == "needs_review":
                break
            time.sleep(1)
        else:
            raise RuntimeError("The report worker did not respond within 30 seconds.")
        extracted = client.api(endpoint + "/observations")
        [observation] = extracted["items"]
        assert observation["testName"] == "HbA1c" and observation["rawValue"] == "6.1"
        reviewed = client.api(endpoint + "/observations", method="PUT", body={
            "revision": extracted["revision"], "items": [{"id": observation["id"], "action": "confirm"}],
        })
        result = client.api("/assessments", 201, method="POST", key=str(uuid4()), body={
            "inputKind": "report", "screenToken": receipt, "reportId": report["id"],
            "reportRevision": reviewed["revision"], "locale": "en-IN",
        })
        assert result["outcome"] == "suggestions" and result["specialty"]["code"] == "endocrinology"
    finally:
        client.api("/me", 202, method="DELETE")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", type=loopback_origin, default="http://localhost:3000")
    parser.add_argument("--mail", type=loopback_origin, default="http://localhost:8025")
    parser.add_argument("--expect-directory-data", action="store_true")
    args = parser.parse_args()
    try:
        verify(DemoClient(args.web, args.mail), args.expect_directory_data)
    except (AssertionError, RuntimeError, URLError, ValueError) as exc:
        print(f"Smoke check failed: {exc}")
        return 1
    print("Compose smoke check passed: web, local OTP, consent, emergency screening, report worker, assessment and directory.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
