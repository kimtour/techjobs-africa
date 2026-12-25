"""Recheck reviewed vacancies on the employers' public hiring systems."""

import json
import re
from datetime import UTC, datetime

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
    (
        "supabase",
        "7c5eb3fc-1087-4c1c-b3a2-a19fe01dd259",
        "Software Engineer - Turso",
        "Remote, Global",
        "Worldwide",
    ),
    (
        "nsc-global",
        "97361907-5090-4c16-b856-03b506b0092a",
        "ServiceNow Admin and Integration Developer",
        "ZA-Remote",
        "South Africa",
    ),
    (
        "rime",
        "5f4fbb85-0a57-4620-9643-938a3432aa5c",
        "Member of Technical Staff, ML Infrastructure",
        "Global",
        "Worldwide",
    ),
    (
        "supabase",
        "3ab0b926-c9b5-4197-aff2-88d5bf009e13",
        "Software Engineer - Functions (Compute)",
        "Remote, Global",
        "Worldwide",
    ),
    (
        "supabase",
        "e569b7f7-fa8f-4139-86f6-4f52b456882d",
        "Software Engineer - Auth",
        "Remote, Global",
        "Worldwide",
    ),
    (
        "whetstoneresearch",
        "56521f37-6217-4711-b0d0-ce18a2511aa5",
        "Backend Engineer",
        "Global",
        "Worldwide",
    ),
    (
        "moxie",
        "6cbe045b-a4be-45d8-9293-8ad31ec37352",
        "Staff AI Engineer",
        "Remote - Global",
        "Worldwide",
    ),
    (
        "firstprinciples",
        "f4e43139-1340-4850-9837-2d3210d77444",
        "Senior Engineering Manager",
        "Anywhere",
        "Worldwide",
    ),
    (
        "rwazi",
        "21ca2582-5797-4488-b46f-5103f9d77226",
        "AI Engineer – Marketing & GTM Systems",
        "Global (Remote)",
        "Worldwide",
    ),
    (
        "supabase",
        "33caf92a-986f-4695-a84c-792720ff832d",
        "Engineering Manager - Realtime",
        "Remote, Global",
        "Worldwide",
    ),
    (
        "supabase",
        "5d09daeb-2d7e-42de-9151-81a1341195c4",
        "Cloud Platform Engineer",
        "Remote, Global",
        "Worldwide",
    ),
)
WORKABLE_ROLES = (
    ("huzzle", "Huzzle", "0ABB1F6E9B", "Web Developer"),
    ("arvo", "ARVO", "DADC9082DD", "Software Engineer - Python and Django"),
    ("huzzle", "Huzzle", "D8285550E0", "Senior DevOps Engineer"),
    ("huzzle", "Huzzle", "C8C9CAB949", "Data Engineer"),
    ("huzzle", "Huzzle", "F28355FB21", "Fullstack Engineer"),
)
METABASE_IDS = {
    "ee8203b5-2cf7-4eae-afd6-3f9724761ad9",
    "5bf3233d-a162-47b2-8d85-d3650b176c6e",
    "85f454d8-e795-4978-8a2b-4b8bfa7d7c37",
    "1b702919-4d0b-4085-baec-8947f9b7e4ee",
}
TETHER_IDS = {2831267, 2797907, 2762204, 2635563, 2609046, 2608460, 2608385, 2608300}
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

    def _board_jobs(self, url: str) -> list[dict]:
        if url not in self.board_jobs:
            response = self._get(url)
            jobs = response.json()["jobs"] if response.is_success else []
            if not isinstance(jobs, list):
                raise ValueError("Invalid employer board")
            self.board_jobs[url] = jobs
        return self.board_jobs[url]

    def _ashby(self, board: str, job_id: str, title: str, city: str, location: str):
        records = self._board_jobs(f"{ASHBY}/{board}")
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
        company = {
            "supabase": "Supabase",
            "nsc-global": "NSC Global",
            "rime": "Rime Labs",
            "whetstoneresearch": "Whetstone Research",
            "moxie": "Moxie",
            "firstprinciples": "FirstPrinciples",
            "rwazi": "Rwazi, Inc.",
            "circle": "Circle",
            "trust-wallet": "Trust Wallet",
        }.get(board, board)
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
        records = self._board_jobs(f"https://apply.workable.com/api/v1/widget/accounts/{board}")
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

    def _metabase(self) -> list[RawJob]:
        response = self._get("https://api.lever.co/v0/postings/metabase?mode=json")
        if not response.is_success:
            return []
        jobs = []
        for record in response.json():
            job_id = record["id"]
            link = f"https://jobs.lever.co/metabase/{job_id}"
            if (
                job_id in METABASE_IDS
                and record.get("hostedUrl") == link
                and record.get("workplaceType") == "remote"
                and record["categories"].get("location") == "Global Remote"
                and record["categories"].get("commitment") == "Full-time (remote)"
            ):
                jobs.append(
                    RawJob(
                        source_id=SOURCE,
                        external_id=job_id,
                        source_publisher="Metabase careers",
                        title=record["text"],
                        company="Metabase",
                        location="Remote · Worldwide",
                        employment_type="Full-time",
                        source_url=link,
                        apply_url=link,
                    )
                )
        return jobs

    def _tether(self) -> list[RawJob]:
        response = self._get("https://tether.recruitee.com/api/offers")
        if not response.is_success:
            return []
        jobs = []
        for record in response.json()["offers"]:
            link = record.get("careers_url") or ""
            if (
                record.get("id") in TETHER_IDS
                and record.get("remote") is True
                and record.get("employment_type_code") == "fulltime_permanent"
                and "worldwide" in record["title"].casefold()
                and link.startswith("https://tether.recruitee.com/o/")
            ):
                jobs.append(
                    RawJob(
                        source_id=SOURCE,
                        external_id=f"tether-{record['id']}",
                        source_publisher="Tether careers",
                        title=record["title"],
                        company="Tether",
                        location="Remote · Worldwide",
                        employment_type="Full-time",
                        published_at=datetime.strptime(
                            record["published_at"], "%Y-%m-%d %H:%M:%S UTC"
                        ).replace(tzinfo=UTC),
                        source_url=link,
                        apply_url=link,
                    )
                )
        return jobs

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        self.board_jobs: dict[str, list[dict]] = {}
        jobs = [self._ashby(*role) for role in ASHBY_ROLES]
        jobs.extend((self._beehiiv(), self._remote_raven()))
        jobs.extend(self._workable(*role) for role in WORKABLE_ROLES)
        jobs.extend(self._metabase())
        jobs.extend(self._tether())
        self.crawl_complete = True
        return [job for job in jobs if job is not None]
