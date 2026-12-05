"""Read published job records embedded in Wellfound's Africa listings."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import httpx

from ingest.models import RawJob
from ingest.normalize.location import normalize_location

SOURCE_ID = "wellfound"
LISTING_URL = "https://wellfound.com/location/africa"
# This posting's description explicitly requires the UK, despite the search label.
# https://wellfound.com/jobs/4630064-principal-implementation-engineer-customer-support
OUT_OF_SCOPE_JOB_IDS = frozenset({"wellfound:4630064"})
GLOBAL_REMOTE_MODES = {"REMOTE", "ONSITE_OR_REMOTE"}
EMEA_LABELS = {"emea", "emeabiam", "europe middle east and africa"}
OTHER_REGION = re.compile(
    r"\b(?:apac|asia[ -]pacific|europe|latam|latin america|north america)\b", re.I
)
NEXT_DATA = re.compile(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _african_location(names: list[str], *, allow_worldwide: bool = False) -> str | None:
    for name in names:
        location = normalize_location(name)
        if location.country_code or location.region in {"Africa", "Sub-Saharan Africa"}:
            return name
        if allow_worldwide and (
            location.region == "Worldwide" or name.casefold().strip() in {"anywhere", "everywhere"}
        ):
            return "Worldwide"
    return None


def _remote_location(record: dict, kind: str | None) -> str | None:
    if record.get("remote") is not True:
        return None

    accepted = record.get("acceptedRemoteLocationNames")
    listed = record.get("locationNames") or []
    region_hints = {name.casefold().strip() for name in listed}
    title = record["title"]
    if accepted:
        explicit = _african_location(accepted, allow_worldwide=True)
        if explicit:
            return explicit
        if any(name.casefold().strip() in EMEA_LABELS for name in accepted):
            return "EMEA"
        return None
    if region_hints & EMEA_LABELS or re.search(r"\bEMEA\b", title, re.I):
        return "EMEA"
    if kind not in GLOBAL_REMOTE_MODES or accepted != []:
        return None
    if any(OTHER_REGION.fullmatch(name) for name in listed) and len(listed) == 1:
        return None
    if OTHER_REGION.search(title):
        return None
    # Wellfound renders an explicit empty remote country list as "Everywhere"
    # for these remote policies. The office/market list serves a different purpose.
    return "Worldwide"


def _job(record: dict, employer: str) -> RawJob | None:
    job_id, slug = record["id"], record["slug"]
    if f"{SOURCE_ID}:{job_id}" in OUT_OF_SCOPE_JOB_IDS:
        return None
    if not re.fullmatch(r"\d+", job_id) or not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("Unexpected Wellfound job identity.")
    kind = (record.get("remoteConfig") or {}).get("kind")
    remote_place = _remote_location(record, kind)
    office = _african_location(record.get("locationNames") or [])
    if remote_place:
        location, workplace = f"Remote · {remote_place}", "Remote"
    elif office and kind != "REMOTE" and (kind or record.get("remote") is False):
        location, workplace = office, "Onsite" if kind == "ONSITE" else None
    else:
        return None
    listing_url = f"https://wellfound.com/jobs/{job_id}-{slug}"
    timestamp = record.get("liveStartAt")
    # A generic founder title needs explicit technical leadership evidence.
    technical_cofounder = record.get("primaryRoleTitle") == "CTO" and re.fullmatch(
        r"co[ -]?founder", record["title"].strip(), re.I
    )
    return RawJob(
        source_id=SOURCE_ID,
        external_id=job_id,
        title=record["title"][:300],
        company=employer[:300],
        technical_context="technical_engineering_management" if technical_cofounder else None,
        location=location,
        workplace_type=workplace,
        published_at=datetime.fromtimestamp(timestamp, UTC) if isinstance(timestamp, int) else None,
        source_url=listing_url,
        apply_url=listing_url,
    )


def parse_listing_page(html: str, page: int) -> tuple[list[RawJob], int]:
    embedded = NEXT_DATA.search(html)
    if not embedded:
        raise ValueError("Wellfound listing data is missing.")
    graph = json.loads(embedded[1])["props"]["pageProps"]["apolloState"]["data"]
    args = json.dumps({"location": "africa", "page": page}, separators=(",", ":"))
    key = f"seoLandingPageJobSearchResults({args})"
    result = graph["ROOT_QUERY"]["talent"][key]
    page_count = result["pageCount"]
    if not isinstance(page_count, int) or (page_count < page and result["startups"]):
        raise ValueError("Unexpected Wellfound pagination.")
    jobs = []
    for company_ref in result["startups"]:
        company = graph[company_ref["__ref"]]
        for listing_ref in company["highlightedJobListings"]:
            job = _job(graph[listing_ref["__ref"]], company["name"])
            if job:
                jobs.append(job)
    return jobs, page_count


class WellfoundAdapter:
    source_id = SOURCE_ID

    def __init__(self, client: httpx.Client | None = None, max_pages: int = 10) -> None:
        self._client = client or httpx.Client(
            headers={"Accept": "text/html", "User-Agent": "TechKaziBot/0.1"}
        )
        self.max_pages = max_pages
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        jobs = {}
        for page in range(1, self.max_pages + 1):
            url = LISTING_URL if page == 1 else f"{LISTING_URL}?page={page}"
            response = self._client.get(url, timeout=20)
            response.raise_for_status()
            batch, page_count = parse_listing_page(response.text, page)
            jobs.update((job.external_id, job) for job in batch)
            if page >= page_count:
                break
        self.crawl_complete = True
        return list(jobs.values())
