"""Recheck reviewed vacancies against their employer's public ATS."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from html import unescape

import httpx

from ingest.adapters.employer_boards import parse_ashby_jobs
from ingest.models import RawJob

SOURCE_ID = "verified_ats"
FRESHNESS = timedelta(days=21)

# Store only reviewed ATS identifiers. Discovery results never enter ingestion.
MKOPA_IDS = {
    "d7b29626-4250-4e54-a24f-bb69dbfc7671",
    "5c740320-d792-4b48-a56f-17b1e3cd5331",
}
GREENHOUSE_JOBS = {
    "wikimedia": (8397050, 8405468, 8432041),
    "acumen": (8972010002,),
    "sandtechholdingslimited": (5049069101,),
}


def _text(value: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", unescape(value))).split())


def _greenhouse_location(board: str, job: dict) -> str | None:
    location = job["location"]["name"].strip()
    description = _text(job["content"])
    if board == "wikimedia" and location == "Remote":
        # Wikimedia's hiring-country list is distinct from mentions in its boilerplate.
        if re.search(r"\bCountries:\s*[^.]{0,400}\bKenya\b", description, re.I):
            return "Remote · Kenya"
    if board == "acumen" and re.search(r"\bNairobi\b", location, re.I):
        if "This is a remote role" in description and "UTC-5 to UTC+5" in description:
            return "Remote · Nairobi, Kenya"
    if board == "sandtechholdingslimited" and location == "Africa":
        if any(office.get("name") == "Remote" for office in job.get("offices", [])):
            return "Remote · Africa"
    return None


def _greenhouse_job(board: str, job_id: int, job: dict) -> RawJob | None:
    path = f"/{board}/jobs/{job_id}"
    url = job["absolute_url"]
    if job["id"] != job_id or url not in {
        f"https://job-boards.greenhouse.io{path}",
        f"https://job-boards.eu.greenhouse.io{path}",
    }:
        raise ValueError("Greenhouse posting identity mismatch")
    location = _greenhouse_location(board, job)
    if not location or not job.get("first_published"):
        return None
    deadline = job.get("application_deadline")
    return RawJob(
        source_id=SOURCE_ID,
        external_id=f"greenhouse:{job_id}",
        title=job["title"].strip(),
        company=job["company_name"],
        location=location,
        published_at=datetime.fromisoformat(job["first_published"]),
        deadline_at=datetime.fromisoformat(deadline) if deadline else None,
        source_url=url,
        apply_url=url,
    )


class VerifiedATSAdapter:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(headers={"User-Agent": "TechKaziBot/0.1"})
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        now = datetime.now(UTC)
        response = self._client.get(
            "https://api.ashbyhq.com/posting-api/job-board/M-KOPA", timeout=25
        )
        response.raise_for_status()
        ashby = response.json()
        reviewed = [
            job
            for job in ashby["jobs"]
            if job["id"] in MKOPA_IDS
            and job.get("location") == "Nairobi"
            and job.get("workplaceType") == "Remote"
        ]
        jobs = []
        for raw in parse_ashby_jobs({"jobs": reviewed}, SOURCE_ID):
            expected = f"https://jobs.ashbyhq.com/M-KOPA/{raw.external_id}"
            if str(raw.source_url) != expected or str(raw.apply_url) != f"{expected}/application":
                raise ValueError("Ashby posting identity mismatch")
            jobs.append(
                raw.model_copy(
                    update={
                        "external_id": f"ashby:{raw.external_id}",
                        "company": "M-KOPA",
                        "location": "Remote · Nairobi, Kenya",
                    }
                )
            )

        for board, job_ids in GREENHOUSE_JOBS.items():
            for job_id in job_ids:
                try:
                    response = self._client.get(
                        f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}",
                        timeout=25,
                    )
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in {404, 410}:
                        # The pipeline requires repeated complete observations before removal.
                        continue
                    raise
                job = _greenhouse_job(board, job_id, response.json())
                if job:
                    jobs.append(job)
        jobs = [
            job
            for job in jobs
            if job.published_at
            and now - FRESHNESS < job.published_at <= now
            and (not job.deadline_at or job.deadline_at > now)
        ]
        self.crawl_complete = True
        return jobs
