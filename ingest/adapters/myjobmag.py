"""Adapter for MyJobMag Kenya's public homepage and latest-job pages."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from time import sleep
from urllib.parse import parse_qs, urljoin, urlparse
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import httpx

from ingest.classify.evidence import enrich_listing_jobs
from ingest.classify.tech import listing_technical_context
from ingest.models import RawJob

SOURCE_ID = "myjobmag"
DEFAULT_FEED_URL = "https://www.myjobmag.co.ke/jobsxml_by_categories.xml"
LISTING_URL = "https://www.myjobmag.co.ke/"
HOST = "www.myjobmag.co.ke"
PAGE_PATH = re.compile(r"/page/[1-9]\d*/?")
KENYA_TIMEZONE = ZoneInfo("Africa/Nairobi")


class _DetailEvidenceParser(HTMLParser):
    """Read only the job-details container, excluding recommendations and scripts."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.ignored_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "aside"):
            self.ignored_depth += 1
        if tag != "div":
            return
        if self.depth:
            self.depth += 1
        elif "job-details" in dict(attrs).get("class", "").split():
            self.depth = 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "aside"):
            self.ignored_depth = max(0, self.ignored_depth - 1)
        if tag == "div" and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth and not self.ignored_depth:
            self.parts.append(data)


def detail_technical_context(title: str, html: str) -> str | None:
    parser = _DetailEvidenceParser()
    parser.feed(html)
    return listing_technical_context(title, unescape(" ".join(parser.parts)))


def _text(item: ElementTree.Element, name: str, *, max_length: int | None = 300) -> str | None:
    value = item.findtext(name)
    if not value or not value.strip():
        return None
    normalized = value.strip()
    return normalized[:max_length] if max_length else normalized


def _external_id(url: str) -> str:
    query_id = parse_qs(urlparse(url).query).get("id", [])
    if query_id:
        return query_id[0]
    return urlparse(url).path.rstrip("/") or url


def _company_from_title(title: str) -> str | None:
    """Recover an explicitly named employer when a listing card omits it."""

    role, separator, company = title.rpartition(" at ")
    if not separator or not role.strip() or not company.strip():
        return None
    normalized = company.strip(" -–—:,")
    return normalized[:300] or None


def parse_myjobmag_feed(content: bytes) -> list[RawJob]:
    """Parse minimal XML fields; production uses the public listing pages."""

    root = ElementTree.fromstring(content)
    items: Sequence[ElementTree.Element] = root.findall(".//item")
    jobs: list[RawJob] = []
    for item in items:
        title = _text(item, "position") or _text(item, "title")
        link = _text(item, "link", max_length=None)
        if not title or not link:
            continue
        published_text = _text(item, "pubDate")
        jobs.append(
            RawJob(
                source_id=SOURCE_ID,
                external_id=_external_id(link),
                title=title,
                company=_text(item, "company") or _company_from_title(title),
                location=_text(item, "location"),
                source_url=link,
                apply_url=link,
                published_at=parsedate_to_datetime(published_text) if published_text else None,
            )
        )
    return jobs


class _ListingPageParser(HTMLParser):
    """Read listing metadata and pagination links, never descriptions or excerpts."""

    def __init__(self, page_url: str, today: date | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.today = today
        self.jobs: list[RawJob] = []
        self.next_page: str | None = None
        self._card: dict[str, str] | None = None
        self._card_li_depth = 0
        self._in_heading = False
        self._in_date = False
        self._date_li_depth: int | None = None
        self._in_location_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if tag in {"link", "a"} and "next" in attributes.get("rel", "").split():
            href = attributes.get("href")
            if href:
                candidate = urljoin(self.page_url, href)
                parsed = urlparse(candidate)
                if (
                    parsed.scheme == "https"
                    and parsed.netloc == HOST
                    and PAGE_PATH.fullmatch(parsed.path)
                    and not (parsed.query or parsed.fragment)
                ):
                    self.next_page = candidate
        if (
            tag == "li"
            and "job-list-li" in attributes.get("class", "").split()
            and self._card is None
        ):
            self._card = {}
            self._card_li_depth = 1
            return
        if self._card is not None and tag == "li":
            self._card_li_depth += 1
            if attributes.get("id") == "job-date":
                self._in_date = True
                self._date_li_depth = self._card_li_depth
        if self._card is not None and tag == "h2":
            self._in_heading = True
        if self._card is not None and tag == "img":
            alt = attributes.get("alt", "")
            if alt.lower().endswith(" logo"):
                self._card["company"] = alt[:-5].strip()
        if tag != "a":
            return
        href = attributes.get("href")
        if self._card is not None and self._in_heading and href:
            self._card["url"] = urljoin(self.page_url, href)
        if self._card is not None and href and "/jobs-location/" in href:
            self._in_location_link = True

    def handle_endtag(self, tag: str) -> None:
        if self._card is not None and tag == "h2":
            self._in_heading = False
        if self._card is not None and tag == "a":
            self._in_location_link = False
        if self._card is not None and tag == "li":
            if self._date_li_depth == self._card_li_depth:
                self._in_date = False
                self._date_li_depth = None
            self._card_li_depth -= 1
            if self._card_li_depth == 0:
                self._append_card()
                self._card = None
                self._in_heading = False
                self._in_date = False
                self._date_li_depth = None
                self._in_location_link = False

    def handle_data(self, data: str) -> None:
        if self._card is None:
            return
        value = " ".join(unescape(data).split())
        if not value:
            return
        if self._in_heading:
            self._card["title"] = f"{self._card.get('title', '')} {value}".strip()
        elif self._in_location_link:
            self._card["location"] = f"{self._card.get('location', '')} {value}".strip()
        elif self._in_date:
            self._card["date"] = f"{self._card.get('date', '')} {value}".strip()

    def _append_card(self) -> None:
        assert self._card is not None
        title = self._card.get("title")
        link = self._card.get("url")
        if not title or not link:
            return
        job = RawJob(
            source_id=SOURCE_ID,
            external_id=_external_id(link),
            title=title[:300],
            company=self._card.get("company") or _company_from_title(title),
            location=self._card.get("location") or None,
            source_url=link,
            apply_url=link,
            published_date=_listing_day(self._card.get("date"), self.today),
        )
        self.jobs.append(job)


def _listing_day(value: str | None, today: date | None = None) -> date | None:
    """Parse the day MyJobMag exposes without inventing a posting time."""

    if not value:
        return None
    reference_day = today or datetime.now(KENYA_TIMEZONE).date()
    normalized = " ".join(value.split())
    # Multi-location cards append "and N other locations" within #job-date.
    # Extract only the leading day/month instead of losing the entire date.
    match = re.match(r"^(\d{1,2}\s+[A-Za-z]+)\b", normalized)
    if not match:
        return None
    normalized = match[1]
    for fmt in ("%d %B", "%d %b"):
        try:
            parsed = datetime.strptime(f"{normalized} {reference_day.year}", f"{fmt} %Y").date()
        except ValueError:
            continue
        return parsed.replace(year=parsed.year - 1) if parsed > reference_day else parsed
    return None


def parse_myjobmag_listing_page(content: str, page_url: str) -> tuple[list[RawJob], str | None]:
    """Parse a public listing page without retaining job descriptions or excerpts."""

    parser = _ListingPageParser(page_url)
    parser.feed(content)
    parser.close()
    return parser.jobs, parser.next_page


class MyJobMagAdapter:
    source_id = SOURCE_ID

    def __init__(
        self,
        client: httpx.Client | None = None,
        listing_url: str = LISTING_URL,
        max_pages: int = 20,
        request_delay_seconds: float = 1.5,
        lookback_days: int = 30,
        today: date | None = None,
    ) -> None:
        self._client = client or httpx.Client(
            headers={"Accept": "text/html", "User-Agent": "TechKaziBot/0.1"}
        )
        self.listing_url = listing_url
        self.max_pages = max_pages
        self.request_delay_seconds = request_delay_seconds
        self.lookback_days = lookback_days
        self.today = today

    def fetch(self) -> list[RawJob]:
        """Read a bounded window of latest listings using public next-page links."""
        self.crawl_complete = False
        page_url: str | None = self.listing_url
        visited: set[str] = set()
        jobs_by_id: dict[str, RawJob] = {}
        today = self.today or datetime.now(KENYA_TIMEZONE).date()
        cutoff = today - timedelta(days=self.lookback_days)
        while page_url and len(visited) < self.max_pages:
            if page_url in visited:
                raise ValueError("Repeated MyJobMag pagination link.")
            if visited:
                sleep(self.request_delay_seconds)
            response = self._client.get(page_url, timeout=15.0)
            response.raise_for_status()
            parser = _ListingPageParser(page_url, today)
            parser.feed(response.text)
            parser.close()
            if not parser.jobs:
                raise ValueError("MyJobMag listing cards are missing.")
            visited.add(page_url)
            for job in parser.jobs:
                if job.published_date is None or job.published_date >= cutoff:
                    jobs_by_id[job.external_id or str(job.source_url)] = job
            if all(job.published_date and job.published_date < cutoff for job in parser.jobs):
                break
            page_url = parser.next_page

        jobs = enrich_listing_jobs(
            list(jobs_by_id.values()),
            self._client,
            allowed_hosts={HOST},
            detail_parser=lambda title, html, _url: detail_technical_context(title, html),
        )
        self.crawl_complete = True
        return jobs
