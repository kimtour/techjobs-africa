"""Read OpenedCareer's rendered public job cards for Kenya."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from time import sleep
from urllib.parse import urlencode, urljoin
from zoneinfo import ZoneInfo

import httpx

from ingest.classify.evidence import enrich_listing_jobs
from ingest.models import RawJob

SOURCE_ID = "openedcareer"
LISTING_URL = "https://openedcareer.com/jobs"
JOB_PATH = re.compile(r"/jobs/(\d+)/[^/]+")


class _ListingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.jobs: list[RawJob] = []
        self.card: dict[str, str] | None = None
        self.capture: tuple[str, str] | None = None
        self.in_pages = False
        self.next_page: int | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "nav" and attrs.get("aria-label") == "Pages":
            self.in_pages = True
        if self.in_pages and tag == "a":
            match = re.fullmatch(r"/jobs\?(?:[^#]*&)?page=(\d+)(?:&[^#]*)?", attrs.get("href", ""))
            if match:
                self.capture = ("a", "pagination")
                self.page_candidate = int(match[1])
                self.page_text = ""
        if tag == "article" and attrs.get("data-testid") == "job-card":
            self.card = {}
        if self.card is None:
            return
        if tag == "a" and (match := JOB_PATH.fullmatch(attrs.get("href", ""))):
            self.card["id"] = match[1]
            self.card["url"] = urljoin(LISTING_URL, match[0])
            self.capture = ("a", "title")
        elif tag == "p" and "title" in self.card and "company" not in self.card:
            self.capture = ("p", "company")
        elif tag == "li" and attrs.get("data-tone") == "grey" and "location" not in self.card:
            self.capture = ("li", "location")
        elif tag == "li" and attrs.get("data-tone") == "blue":
            self.capture = ("li", "posted")

    def handle_data(self, data):
        if not self.capture or not (value := data.strip()):
            return
        _, field = self.capture
        if field == "pagination":
            self.page_text += value
        elif self.card is not None:
            self.card[field] = f"{self.card.get(field, '')} {value}".strip()

    def handle_endtag(self, tag):
        if self.capture and self.capture[0] == tag:
            if self.capture[1] == "pagination" and self.page_text.startswith("Next"):
                self.next_page = self.page_candidate
            self.capture = None
        if tag == "nav":
            self.in_pages = False
        if tag == "article" and self.card is not None:
            card, self.card = self.card, None
            if not {"title", "url", "id"} <= card.keys():
                return
            self.jobs.append(
                RawJob(
                    source_id=SOURCE_ID,
                    external_id=card["id"],
                    title=card["title"][:300],
                    company=card.get("company", "")[:300] or None,
                    location=card.get("location") or None,
                    source_url=card["url"],
                    apply_url=card["url"],
                    published_date=_posted_date(card.get("posted", "")),
                )
            )


def _posted_date(value: str) -> date | None:
    today = datetime.now(ZoneInfo("Africa/Nairobi")).date()
    if value.casefold() == "new today":
        return today
    match = re.fullmatch(r"(\d+)d ago", value, re.I)
    return today - timedelta(days=int(match[1])) if match else None


def parse_listing_page(html: str) -> tuple[list[RawJob], int | None]:
    parser = _ListingParser()
    parser.feed(html)
    parser.close()
    return parser.jobs, parser.next_page


class OpenedCareerAdapter:
    source_id = SOURCE_ID

    def __init__(
        self,
        client: httpx.Client | None = None,
        max_pages: int = 10,
        request_delay_seconds: float = 1.5,
    ) -> None:
        self._client = client or httpx.Client(
            headers={"Accept": "text/html", "User-Agent": "TechKaziBot/0.1"}
        )
        self.max_pages = max_pages
        self.request_delay_seconds = request_delay_seconds

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        jobs = {}
        for page in range(1, self.max_pages + 1):
            if page > 1:
                sleep(self.request_delay_seconds)
            query = urlencode({"country": "KE", "page": page})
            response = self._client.get(f"{LISTING_URL}?{query}", timeout=15.0)
            response.raise_for_status()
            batch, next_page = parse_listing_page(response.text)
            if not batch or (next_page is not None and next_page != page + 1):
                raise ValueError("OpenedCareer job cards or pagination are missing.")
            jobs.update((job.external_id, job) for job in batch)
            if next_page is None:
                break
        enhanced = enrich_listing_jobs(
            list(jobs.values()), self._client, allowed_hosts={"openedcareer.com"}
        )
        self.crawl_complete = True
        return enhanced
