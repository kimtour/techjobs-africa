"""Recheck reviewed vacancies on the employers' public hiring systems."""

import json
import re
from datetime import datetime

import httpx
from lxml import html

from ingest.adapters.employer_boards import parse_ashby_jobs
from ingest.models import RawJob

SOURCE = "reviewed_employer_jobs"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board"
ASHBY_ROLES = (
    (
        "M-KOPA",
        "b363ffb3-3635-461c-9bb0-e7ab663d15e2",
        "Lead Security Engineer",
        "Nairobi",
        "Kenya",
    ),
    (
        "circle",
        "c5813a45-dc1d-452c-9961-a303d902b69c",
        "Lead Engineer, Growth",
        "Anywhere",
        "Worldwide",
    ),
    (
        "trust-wallet",
        "87c32867-4e32-473c-b818-8eae0306f46a",
        "Senior AI Engineer",
        "Remote - Global",
        "Worldwide",
    ),
    (
        "trust-wallet",
        "aec7dcb2-241d-4e76-a876-a45db14a1851",
        "Senior Data Engineer",
        "Remote - Global",
        "Worldwide",
    ),
)
WORKABLE_ROLES = (
    ("huzzle", "Huzzle", "0ABB1F6E9B", "Web Developer"),
    ("arvo", "ARVO", "DADC9082DD", "Software Engineer - Python and Django"),
)
BEEHIIV = "https://beehiiv.bamboohr.com/careers/85"
RAVEN_BOARD = "https://apply.workable.com/api/v1/widget/accounts/remote-raven"
RAVEN_APPLY = "https://apply.workable.com/j/9A33E6B941"
RAVEN_POSTING = (
    "https://jobs.workable.com/view/sv7RnTYLgRqUtpJHQZ6hn1/"
    "remote-ai-specialist-in-kenya-at-remote-raven"
)
RAVEN_ID = "d69e6593-1acc-4bcc-b4ec-b47cb6e13e9a"


class ReviewedEmployerJobsAdapter:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(headers={"User-Agent": "TechKaziBot/0.1"})
        self.crawl_complete = False

    def _get(self, url: str) -> httpx.Response:
        try:
            response = self._client.get(url, timeout=25)
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code not in (404, 410):
                raise
            return error.response
        return response

    def _ashby(self, board: str, job_id: str, title: str, city: str, location: str):
        response = self._get(f"{ASHBY}/{board}")
        if not response.is_success:
            return None
        records = response.json()["jobs"]
        if not isinstance(records, list):
            raise ValueError("Invalid reviewed Ashby board")
        original = next((item for item in records if item.get("id") == job_id), None)
        url = f"https://jobs.ashbyhq.com/{board}/{job_id}"
        if (
            not original
            or original.get("title") != title
            or original.get("location") != city
            or original.get("jobUrl", "").casefold() != url.casefold()
            or original.get("applyUrl", "").casefold() != f"{url}/application".casefold()
            or original.get("employmentType") != "FullTime"
            or original.get("workplaceType") != "Remote"
        ):
            return None
        company = {"circle": "Circle", "trust-wallet": "Trust Wallet"}.get(board, board)
        jobs = parse_ashby_jobs({"jobs": [original]}, SOURCE)
        if jobs:
            return jobs[0].model_copy(
                update={
                    "company": company,
                    "source_publisher": f"{company} careers",
                    "location": f"Remote · {location}",
                    "employment_type": "Full-time",
                }
            )
        return None

    def _beehiiv(self) -> RawJob | None:
        response = self._get(f"{BEEHIIV}/detail")
        if not response.is_success:
            return None
        record = response.json()["result"]["jobOpening"]
        title = "AI Internal Tools Engineer (Global)"
        if (
            record.get("jobOpeningShareUrl") != BEEHIIV
            or record.get("jobOpeningName") != title
            or record.get("jobOpeningStatus") != "Open"
            or record.get("employmentStatusLabel") != "Full-Time"
            or str(record.get("locationType")) != "1"
            or any((record.get("atsLocation") or {}).values())
        ):
            return None
        return RawJob(
            source_id=SOURCE,
            external_id="beehiiv-85",
            source_publisher="beehiiv careers",
            title=title,
            company="beehiiv",
            location="Remote · Worldwide",
            employment_type="Full-time",
            published_date=datetime.fromisoformat(record["datePosted"]).date(),
            source_url=BEEHIIV,
            apply_url=BEEHIIV,
        )

    def _remote_raven(self) -> RawJob | None:
        response = self._get(RAVEN_BOARD)
        if not response.is_success:
            return None
        records = response.json()["jobs"]
        if not isinstance(records, list):
            raise ValueError("Invalid Remote Raven listing response")
        original = next((item for item in records if item.get("shortcode") == "9A33E6B941"), None)
        if (
            not original
            or original.get("title") != "AI Specialist"
            or original.get("telecommuting") is not True
            or original.get("country") != "Kenya"
            or original.get("url") != RAVEN_APPLY
        ):
            return None
        detail = self._get(RAVEN_POSTING)
        if not detail.is_success:
            return None
        for script in html.fromstring(detail.content).xpath(
            '//script[@type="application/ld+json"]/text()'
        ):
            item = json.loads(script)
            if (
                not isinstance(item, dict)
                or item.get("@type") != "JobPosting"
                or item.get("id") != RAVEN_ID
                or item.get("title") != "AI Specialist"
                or item.get("jobLocationType") != "TELECOMMUTE"
                or item.get("applicantLocationRequirements", {}).get("name") != "Kenya"
                or not re.search(
                    r"\bthis is a full[- ]time role\b", item.get("requirementsSection", ""), re.I
                )
            ):
                continue
            return RawJob(
                source_id=SOURCE,
                external_id=RAVEN_ID,
                source_publisher="Remote Raven careers",
                title=item["title"],
                company="Remote Raven",
                location="Remote · Kenya",
                employment_type="Full-time",
                published_at=datetime.fromisoformat(item["datePosted"]),
                source_url=RAVEN_POSTING,
                apply_url=RAVEN_APPLY,
            )
        return None

    def _workable(self, board: str, company: str, shortcode: str, title: str) -> RawJob | None:
        response = self._get(f"https://apply.workable.com/api/v1/widget/accounts/{board}")
        if not response.is_success:
            return None
        records = response.json()["jobs"]
        if not isinstance(records, list):
            raise ValueError("Invalid reviewed Workable board")
        link = f"https://apply.workable.com/j/{shortcode}"
        original = next(
            (
                job
                for job in records
                if job.get("shortcode") == shortcode
                and job.get("title") == title
                and job.get("country") == "South Africa"
                and job.get("employment_type") == "Full-time"
                and job.get("telecommuting") is True
                and job.get("url") == link
            ),
            None,
        )
        if not original:
            return None
        return RawJob(
            source_id=SOURCE,
            external_id=f"{board}-{shortcode}",
            source_publisher=f"{company} careers",
            title=original["title"],
            company=company,
            location="Remote · South Africa",
            employment_type="Full-time",
            published_date=datetime.fromisoformat(original["published_on"]).date(),
            source_url=link,
            apply_url=link,
        )

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        jobs = [self._ashby(*role) for role in ASHBY_ROLES]
        jobs.extend((self._beehiiv(), self._remote_raven()))
        jobs.extend(self._workable(*role) for role in WORKABLE_ROLES)
        self.crawl_complete = True
        return [job for job in jobs if job is not None]
