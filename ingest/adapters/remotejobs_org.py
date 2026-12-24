"""Discover with RemoteJobs.org and verify supported roles on employer boards."""

from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import yaml

from ingest.models import RawJob
from ingest.normalize.location import CONFIG_PATH

SOURCE = "remotejobs_org"
PUBLISHER = "RemoteJobs.org"
API = "https://remotejobs.org/api/v1/jobs"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board"
BOARDS = {"supabase": "supabase", "elevenlabs": "ElevenLabs"}
COUNTRIES = ("KE", "ZA", "NG", "GH", "MA", "EG")
WORLDWIDE = {"remote, global", "remote, worldwide", "worldwide", "global"}
ELEVENLABS_JOB = "709b53e4-9db5-47ae-9c4b-a6fb9f33044c"
ELEVENLABS_SOURCE_ID = "f85cfeec-c61f-42f1-b8d6-8441af20d3cc"
ELEVENLABS_LOCATION = (
    "this role is remote and can be executed globally.",
    "we prefer candidates based in gmt to gmt+3 or uk.",
)


def uuid_text(value: object) -> str | None:
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            return None
    return None


def normalized(value: str) -> str:
    return " ".join(value.casefold().split())


class RemoteJobsOrgAdapter:
    def __init__(self, client: httpx.Client | None = None):
        self._client = client or httpx.Client(headers={"User-Agent": "TechKaziBot/0.1"})
        countries = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["countries"]
        self.location_names = {
            normalized(country["name"]): country["name"]
            for country in countries
            if country["code"] not in {"US", "GB", "CA", "EU"}
        }
        self.crawl_complete = False

    def _get(self, url, **params):
        response = self._client.get(url, params=params, timeout=25)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Invalid remote job feed response")
        return payload

    def _originals(self, board: str) -> dict[str, dict]:
        records = self._get(f"{ASHBY}/{board}").get("jobs")
        if not isinstance(records, list):
            raise ValueError("Invalid employer board response")
        originals = {}
        for record in records:
            url = urlsplit(record["jobUrl"])
            parts = url.path.strip("/").split("/")
            if (
                url.scheme == "https"
                and url.netloc == "jobs.ashbyhq.com"
                and len(parts) == 2
                and parts[0].casefold() == board.casefold()
                and (job_id := uuid_text(parts[1]))
            ):
                originals[job_id] = record
        return originals

    def _location(self, original: dict, original_id: str) -> str | None:
        place = normalized(original.get("location") or "")
        if (
            place in WORLDWIDE
            and not original.get("secondaryLocations")
            and not original.get("address")
        ):
            return "Worldwide"
        if place in self.location_names:
            return self.location_names[place]
        if original_id == ELEVENLABS_JOB:
            description = normalized(original.get("descriptionPlain") or "")
            if all(clause in description for clause in ELEVENLABS_LOCATION):
                return "Worldwide"
        return None

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        boards: dict[str, dict[str, dict]] = {}
        discovered: dict[str, dict] = {}
        for country in COUNTRIES:
            payload = self._get(
                API,
                country=country,
                type="full-time",
                workArrangement="remote",
                eligibility="known",
                limit=50,
            )
            rows, pagination = payload.get("data"), payload.get("pagination")
            if not isinstance(rows, list) or not isinstance(pagination, dict) or len(rows) > 50:
                raise ValueError("Invalid RemoteJobs.org listing response")
            for row in rows:
                if external_id := uuid_text(row.get("id")):
                    discovered.setdefault(external_id, row)

        verified = []
        for external_id, row in discovered.items():
            company = (row.get("company") or {}).get("name")
            title = row.get("title")
            if not isinstance(company, str) or not isinstance(title, str):
                continue
            board = BOARDS.get(normalized(company))
            original_id = uuid_text(row.get("employer_job_id"))
            if board == "ElevenLabs" and external_id == ELEVENLABS_SOURCE_ID:
                original_id = ELEVENLABS_JOB
            if (
                not board
                or not original_id
                or "FULL_TIME" not in (row.get("employment_types") or [])
            ):
                continue

            if board not in boards:
                boards[board] = self._originals(board)
            original = boards[board].get(original_id)
            if (
                not original
                or original.get("isListed") is not True
                or original.get("workplaceType") != "Remote"
                or original.get("employmentType") != "FullTime"
                or normalized(original["title"]) != normalized(title)
            ):
                continue
            location = self._location(original, original_id)
            if not location:
                continue

            link = row.get("apply_url") or ""
            url = urlsplit(link)
            if (
                url.scheme != "https"
                or url.netloc != "remotejobs.org"
                or not url.path.startswith("/remote-jobs/")
                or len(url.path) <= len("/remote-jobs/")
                or url.fragment
            ):
                raise ValueError("Invalid RemoteJobs.org application link")
            published = datetime.fromisoformat(row["posted_at"])
            if published.utcoffset() is None:
                raise ValueError("Missing RemoteJobs.org posting timezone")
            verified.append(
                RawJob(
                    source_id=SOURCE,
                    source_publisher=PUBLISHER,
                    external_id=external_id,
                    title=title,
                    company=company,
                    published_at=published,
                    employment_type="Full-time",
                    location=f"Remote · {location}",
                    source_url=link,
                    apply_url=link,
                )
            )
        self.crawl_complete = True
        return verified
