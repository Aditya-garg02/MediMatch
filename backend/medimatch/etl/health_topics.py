"""Download official, reusable MedlinePlus topic summaries for clinical catalog review."""
from datetime import UTC, datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import httpx

from .sources import USER_AGENT

INDEX = "https://medlineplus.gov/xml.html"


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def collect(output: Path) -> dict:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=45, follow_redirects=True) as client:
        index = client.get(INDEX)
        index.raise_for_status()
        links = re.findall(r'href=["\x27]([^"\x27]*mplus_topics_\d{4}-\d{2}-\d{2}\.xml)["\x27]', index.text)
        if not links:
            raise ValueError("MedlinePlus XML index format changed.")
        source = urljoin(INDEX, sorted(links)[-1])
        response = client.get(source)
        response.raise_for_status()
        if len(response.content) > 60_000_000 or b"<!ENTITY" in response.content:
            raise ValueError("Unexpected MedlinePlus XML content.")
    topics = []
    for item in ET.fromstring(response.content).findall("health-topic"):
        if item.get("language") != "English":
            continue
        parser = Text()
        parser.feed(item.findtext("full-summary", ""))
        topics.append({"id": item.get("id"), "name": item.get("title"), "sourceUrl": item.get("url"),
                       "summary": " ".join(parser.parts),
                       "groups": [g.text for g in item.findall("group")],
                       "aliases": [g.text for g in item.findall("also-called")],
                       "icd10": None, "requiresClinicalReview": True, "status": "reference_only"})
    if len(topics) < 400:
        raise ValueError("Reference export unexpectedly has fewer than 400 English health topics.")
    bundle = {"publisher": "MedlinePlus.gov", "sourceUrl": source,
              "licenseUrl": "https://medlineplus.gov/about/using/usingcontent/",
              "collectedAt": datetime.now(UTC).isoformat(), "sha256": sha256(response.content).hexdigest(),
              "note": "Health topics include symptoms and procedures. ICD mapping, specialist, triage and clinical scoring require review.",
              "topics": topics}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"topics": len(topics), "output": str(output), "sourceUrl": source,
            "activeAssessmentRulesAdded": 0}
