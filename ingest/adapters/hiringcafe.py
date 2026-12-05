"""Read the public HiringCafe search connector and retain listing metadata only."""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlsplit, urlunsplit

import httpx

from ingest.models import RawJob
from ingest.normalize.location import normalize_location

SOURCE_ID = "hiringcafe"
ENDPOINT = "https://hiringcafe.com/api/mcp"
SEARCHES = (("Kenya", "Onsite"), ("Kenya", "Hybrid"), ("Kenya", "Remote"), ("Africa", "Remote"))
TECH_DEPARTMENTS = [
    "Engineering",
    "Software Development",
    "Information Technology",
    "Data and Analytics",
    "Design",
    "Product Management",
]
SEARCH_LIMIT = 25
AFRICA = {"africa", "africa-wide", "all africa", "sub-saharan africa"}
WORLDWIDE = {"worldwide", "anywhere", "anywhere in the world", "global"}
JOB_HEADER = re.compile(
    r"^### \[(.+)\]\((https://hiringcafe\.com/job/[^\s]+)\)[ \t]*\r?\n"
    r"\*\*(.+)\*\*[ \t]*\r?\n",
    re.M,
)


def _location(value: str, workplace: str) -> str | None:
    places = re.split(r"\s+or\s+|\s*;\s*", value.strip(), flags=re.I)
    for place in places:
        place = re.sub(r"\s+\+\d+ more$", "", place, flags=re.I)
        if normalize_location(place).country_code == "KE":
            return f"Remote · {place}" if workplace == "Remote" else place
    if workplace == "Remote":
        labels = {place.casefold().strip() for place in places}
        if labels & AFRICA:
            return "Remote · Africa"
        if labels & WORLDWIDE:
            return "Remote · Worldwide"
    return None


def _parse_search(payload: dict) -> list[RawJob]:
    result = payload["result"]
    if result.get("isError"):
        raise ValueError("HiringCafe did not complete its search.")

    # The search text contains more listings than the compact widget, along
    # with the full location labels and original calendar dates.
    returned = result["_meta"]["hiringcafe.com/job-cards"]["returned"]
    text = result["content"][0]["text"]
    headers = list(JOB_HEADER.finditer(text))
    if not 0 <= returned <= SEARCH_LIMIT or len(headers) != returned:
        raise ValueError("HiringCafe search result count does not match the listing headers.")

    jobs = []
    for header in headers:
        title, listing, company = header.groups()
        details = text[header.end() :].split("\n\n", 1)[0]
        fields = dict(re.findall(r"^- \*\*([^*]+):\*\* (.+)$", details, re.M))
        job_id = fields["Job ID"]
        workplace = fields["Workplace"]
        if workplace not in {"Remote", "Onsite", "Hybrid"}:
            continue
        location = _location(fields["Location"], workplace)
        if not location:
            continue
        url = urlsplit(listing)
        if (
            not re.fullmatch(r"[a-z0-9]+", job_id)
            or url.scheme != "https"
            or url.netloc != "hiringcafe.com"
            or not re.fullmatch(rf"/job/(?:[a-z0-9-]+-)?{job_id}", url.path)
        ):
            raise ValueError("HiringCafe listing URL does not match its source ID.")
        published = fields.get("Posted")
        listing_url = urlunsplit((url.scheme, url.netloc, url.path, "", ""))
        jobs.append(
            RawJob(
                source_id=SOURCE_ID,
                external_id=job_id,
                title=title.strip(),
                company=company.strip(),
                location=location,
                workplace_type=workplace,
                published_date=date.fromisoformat(published) if published else None,
                source_url=listing_url,
                apply_url=listing_url,
            )
        )
    return jobs


class HiringCafeAdapter:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(
            headers={
                "Accept": "application/json, text/event-stream",
                "User-Agent": "TechKaziBot/0.1",
            }
        )
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        jobs = {}
        searches = [
            {
                "location": location,
                "workplace_types": [workplace],
                "limit": SEARCH_LIMIT,
                **({"departments": TECH_DEPARTMENTS} if targeted else {}),
            }
            for targeted in (False, True)
            for location, workplace in SEARCHES
        ]
        for number, arguments in enumerate(searches, start=1):
            response = self._client.post(
                ENDPOINT,
                json={
                    "jsonrpc": "2.0",
                    "method": "tools/call",
                    "id": number,
                    "params": {
                        "name": "search_jobs",
                        "arguments": arguments,
                    },
                },
                timeout=25,
            )
            response.raise_for_status()
            for job in _parse_search(response.json()):
                jobs[job.external_id] = job
        self.crawl_complete = True
        return list(jobs.values())
