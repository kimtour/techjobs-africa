"""Read a bounded window of Kenya Moja's public job listings."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, time
from urllib.parse import parse_qs, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from lxml import html

from ingest.classify.eligibility import classify_eligibility
from ingest.classify.evidence import description_technical_context
from ingest.classify.tech import (
    classification_title,
    classify_technology_title,
    has_non_technical_exclusion,
    needs_detail_technical_context,
)
from ingest.m0_probe import CONTACT_EMAIL, CONTACT_URL, HEADERS
from ingest.models import EligibilityLevel, RawJob

SOURCE_ID = "kenya_moja"
LISTING_URL = "https://www.kenyamoja.com/jobs"
GENERAL_PAGE_LIMIT = 2
STREAM_SEGMENT = re.compile(r'\$RS\("(S:[\da-f]+)","(P:[\da-f]+)"\)')
NAIROBI = ZoneInfo("Africa/Nairobi")
SOFTWARE_QA = re.compile(
    r"\b(?:software|web application|mobile application|SDET|selenium|playwright|cypress|"
    r"regression test|test automation|API test)",
    re.I,
)


def _job_url(value: str) -> str | None:
    url = urlsplit(urljoin(LISTING_URL, value))
    parts = url.path.strip("/").split("/")
    if (
        url.scheme == "https"
        and url.netloc == "www.kenyamoja.com"
        and len(parts) == 2
        and parts[0] == "jobs"
        and parts[1]
    ):
        return f"{LISTING_URL}/{parts[1]}"
    return None


def _parse_listing(page_html: str, page_url: str) -> tuple[list[str], str | None]:
    tree = html.fromstring(page_html)
    rows = tree.xpath('//li[@data-testid="job-row"]')
    if tree.xpath('//li[@data-testid="job-row"]//template'):
        # The server can stream a card's title and employer as separate HTML fragments.
        # Attach only the fragments explicitly paired with placeholders in the response.
        for script in tree.xpath("//script/text()"):
            for segment_id, placeholder_id in STREAM_SEGMENT.findall(script):
                segment = tree.get_element_by_id(segment_id, None)
                placeholder = tree.get_element_by_id(placeholder_id, None)
                if segment is not None and placeholder is not None:
                    for element in list(segment):
                        placeholder.addprevious(element)
                    placeholder.getparent().remove(placeholder)
    if not rows and not tree.xpath('//h2[normalize-space()="There are no open jobs right now"]'):
        raise ValueError("Kenya Moja listing has no job rows or empty-state marker")

    candidates = []
    valid_rows = 0
    for row in rows:
        title = row.xpath("normalize-space(h3/a | div/h3/a)")
        href = row.xpath("string(h3/a/@href | div/h3/a/@href)")
        job_url = _job_url(href)
        if not title or not job_url:
            if row.xpath(".//template"):
                continue
            raise ValueError("Kenya Moja listing contains an invalid job row")
        valid_rows += 1
        company = row.xpath('normalize-space(.//a[starts-with(@href, "/companies/")])')
        role = classification_title(title, company)
        if classify_technology_title(role).category or (
            not has_non_technical_exclusion(role) and needs_detail_technical_context(role)
        ):
            candidates.append(job_url)

    if rows and not valid_rows:
        raise ValueError("Kenya Moja listing did not render any complete job rows")

    next_link = tree.xpath('string(//a[@rel="next"]/@href)')
    if not next_link:
        return candidates, None

    next_page = urljoin(page_url, next_link)
    parsed = urlsplit(next_page)
    current_options = parse_qs(urlsplit(page_url).query)
    next_options = parse_qs(parsed.query)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "www.kenyamoja.com"
        or parsed.path != "/jobs"
        or next_options.get("industry") != current_options.get("industry")
        or next_options.get("page", [""])[0] != str(int(current_options.get("page", ["1"])[0]) + 1)
    ):
        raise ValueError("Kenya Moja published an unexpected pagination link")
    return candidates, next_page


def _parse_job(page_html: str, job_url: str, *, now: datetime) -> RawJob | None:
    tree = html.fromstring(page_html)
    for script in tree.xpath('//script[@type="application/ld+json"]/text()'):
        posting = json.loads(script)
        if isinstance(posting, dict) and posting.get("@type") == "JobPosting":
            break
    else:
        raise ValueError("Kenya Moja vacancy has no JobPosting metadata")

    if _job_url(posting["url"]) != job_url:
        raise ValueError("Kenya Moja vacancy identity does not match the requested listing")
    title = " ".join(posting["title"].split())
    company = (posting.get("hiringOrganization") or {}).get("name")
    role = classification_title(title, company)
    category = classify_technology_title(role).category
    context = None if category else description_technical_context(role, posting.get("description"))
    if not category and not context:
        return None
    if category == "QA / Testing" and not SOFTWARE_QA.search(
        f"{title} {posting.get('description', '')}"
    ):
        return None

    address = (posting.get("jobLocation") or {}).get("address") or {}
    if address.get("addressCountry") == "KE":
        address = {**address, "addressCountry": "Kenya"}
    location = list(
        dict.fromkeys(
            part
            for field in ("addressLocality", "addressRegion", "addressCountry")
            if (part := address.get(field))
        )
    )
    remote = posting.get("jobLocationType") == "TELECOMMUTE"
    if remote:
        applicants = posting.get("applicantLocationRequirements")
        if isinstance(applicants, dict):
            applicants = [applicants]
        if eligible := [
            item["name"]
            for item in applicants or []
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]:
            location = ["Kenya" if name == "KE" else name for name in eligible]

    location_text = ", ".join(location)[:2000] or None
    if context and classify_eligibility(location=location_text, title=title).level not in {
        EligibilityLevel.CONFIRMED,
        EligibilityLevel.LIKELY,
    }:
        return None

    posted = posting["datePosted"]
    posted_at = datetime.fromisoformat(posted) if len(posted) > 10 else None
    if posted_at and posted_at.tzinfo is None:
        posted_at = posted_at.replace(tzinfo=NAIROBI)
    deadline = posting.get("validThrough")
    deadline_at = None
    if deadline:
        deadline_at = (
            datetime.fromisoformat(deadline)
            if len(deadline) > 10
            else datetime.combine(date.fromisoformat(deadline), time.max, tzinfo=NAIROBI)
        )
        if deadline_at.tzinfo is None:
            deadline_at = deadline_at.replace(tzinfo=NAIROBI)
        if deadline_at <= now:
            return None

    href = tree.xpath('string(//a[@data-testid="apply-end"]/@href)')
    apply_url = urljoin(job_url, href)
    parsed_apply = urlsplit(apply_url)
    if (
        parsed_apply.scheme not in {"http", "https"}
        or not parsed_apply.hostname
        or (
            parsed_apply.path.rstrip("/") in {"", "/jobs", "/careers"}
            and not parsed_apply.query
            and not parsed_apply.fragment
        )
    ):
        apply_url = job_url

    return RawJob(
        source_id=SOURCE_ID,
        external_id=job_url.rsplit("/", 1)[-1],
        title=title[:300],
        company=company[:300] if company else None,
        location=location_text,
        workplace_type="Remote" if remote else None,
        technical_context=context,
        source_url=job_url,
        apply_url=apply_url,
        published_at=posted_at,
        published_date=date.fromisoformat(posted[:10]),
        deadline_at=deadline_at,
        employment_type=tree.xpath(
            'normalize-space(//dl[@data-testid="job-facts"]/dt[normalize-space()="Job type"]'
            "/following-sibling::dd[1])"
        )[:100]
        or None,
    )


class KenyaMojaAdapter:
    source_id = SOURCE_ID

    def __init__(self, client: httpx.Client | None = None) -> None:
        contact = CONTACT_URL or CONTACT_EMAIL or "https://techkazi.pages.dev/"
        headers = {**HEADERS, "User-Agent": f"TechKaziBot/0.1 (+{contact})"}
        self._client = client or httpx.Client(headers=headers)
        self.max_pages = 15
        self.target_jobs = 185
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        candidates: dict[str, None] = {}
        for page, page_limit in (
            (LISTING_URL, GENERAL_PAGE_LIMIT),
            (f"{LISTING_URL}?industry=ict", self.max_pages),
        ):
            for _ in range(page_limit):
                response = self._client.get(page)
                response.raise_for_status()
                links, page = _parse_listing(response.text, page)
                candidates.update(dict.fromkeys(links))
                if not page:
                    break

        jobs = []
        now = datetime.now(NAIROBI)
        for job_url in list(candidates)[: self.target_jobs]:
            try:
                response = self._client.get(job_url)
                response.raise_for_status()
            except httpx.HTTPStatusError as error:
                # A single unavailable detail is neither an expiry signal nor a valid advert.
                if error.response.status_code in {404, 410}:
                    continue
                raise
            if job := _parse_job(response.text, job_url, now=now):
                jobs.append(job)

        self.crawl_complete = True
        return jobs
