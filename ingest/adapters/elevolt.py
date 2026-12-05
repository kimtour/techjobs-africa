"""Adapter for Elevolt’s public jobs page."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from time import sleep
from typing import Any

import httpx

from ingest.classify.evidence import description_technical_context
from ingest.models import RawJob

SOURCE_ID = "elevolt"
LISTING_URL = "https://jobs.elevolt.co.ke/jobs"
NEXT_DATA = re.compile(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
JOB_URL_TEMPLATE = "https://jobs.elevolt.co.ke/job/{slug}"


def _date(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_elevolt_jobs(payload: Mapping[str, Any]) -> list[RawJob]:
    """Keep metadata and scoped technical evidence, never descriptions or excerpts."""

    records = payload.get("data")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("Elevolt response data must be a JSON list.")

    jobs: list[RawJob] = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        external_id = record.get("jid")
        title = record.get("title")
        slug = record.get("slug")
        owner = record.get("owner")
        company = owner.get("name") if isinstance(owner, Mapping) else None
        location = record.get("location_display") or record.get("location")
        if not all(isinstance(value, str) and value for value in (external_id, title, slug)):
            continue
        jobs.append(
            RawJob(
                source_id=SOURCE_ID,
                external_id=external_id,
                title=title[:300],
                technical_context=description_technical_context(title, record.get("description")),
                company=company[:300] if isinstance(company, str) else None,
                location=location[:300] if isinstance(location, str) else None,
                source_url=JOB_URL_TEMPLATE.format(slug=slug),
                apply_url=JOB_URL_TEMPLATE.format(slug=slug),
                published_at=_date(record.get("created_at")),
            )
        )
    return jobs


class ElevoltAdapter:
    source_id = SOURCE_ID

    def __init__(
        self,
        client: httpx.Client | None = None,
        max_pages: int = 5,
        request_delay_seconds: float = 1.5,
    ) -> None:
        self._client = client or httpx.Client(
            headers={"Accept": "text/html", "User-Agent": "TechKaziBot/0.1"}
        )
        self.max_pages = max_pages
        self.request_delay_seconds = request_delay_seconds

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        jobs: list[RawJob] = []
        for page in range(1, self.max_pages + 1):
            if page > 1:
                sleep(self.request_delay_seconds)
            response = self._client.get(LISTING_URL, params={"page": page}, timeout=15.0)
            response.raise_for_status()
            match = NEXT_DATA.search(response.text)
            if not match:
                raise ValueError("Elevolt listings data is missing.")
            props = json.loads(match[1])["props"]["pageProps"]
            queries = props["dehydratedState"]["queries"]
            payload = next(q["state"]["data"] for q in queries if q["queryKey"][0] == "jobPosts")
            meta = payload["meta"]
            if meta["current_page"] != page or not isinstance(meta["last_page"], int):
                raise ValueError("Unexpected Elevolt page identity.")
            jobs.extend(parse_elevolt_jobs(payload))
            if page >= meta["last_page"]:
                break
        self.crawl_complete = True
        return jobs
