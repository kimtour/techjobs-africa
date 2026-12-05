"""Import public HiringCafe cards from an operator-reviewed search."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

from ingest.models import RawJob

SOURCE_ID = "hiringcafe"
FRESHNESS = timedelta(days=21)
WORKPLACES = {"Remote": "Remote", "Hybrid": "Hybrid", "Onsite": "Onsite", "Field": "Field"}


def _location(value: str, workplace: str) -> str | None:
    places = re.split(r"\s+or\s+", value.strip(), flags=re.I)
    for place in places:
        if place.casefold().split(",")[0].strip() in {"nairobi", "nairobi county"}:
            return "Nairobi, Kenya"
    if workplace == "Remote":
        for region, labels in (
            ("Kenya", {"kenya"}),
            ("Africa", {"africa", "africa-wide", "all africa"}),
            ("Worldwide", {"worldwide", "anywhere", "anywhere in the world", "global"}),
        ):
            if any(place.casefold().strip() in labels for place in places):
                return f"Remote · {region}"
    return None


class HiringCafeAdapter:
    def __init__(self) -> None:
        self.crawl_complete = False

    def fetch(self) -> list[RawJob]:
        self.crawl_complete = False
        rows = json.loads(os.environ["HIRINGCAFE_JOBS"])
        if not isinstance(rows, list) or not 1 <= len(rows) <= 25:
            raise ValueError("Import 1 to 25 reviewed HiringCafe results.")

        now = datetime.now(UTC)
        jobs = []
        for row in rows:
            job_id = row["id"]
            url = urlsplit(row["applyUrl"])
            if (
                not re.fullmatch(r"[a-z0-9]+", job_id)
                or url.scheme != "https"
                or url.netloc != "hiringcafe.com"
                or not re.fullmatch(rf"/job/(?:[a-z0-9-]+-)?{job_id}", url.path)
            ):
                raise ValueError("HiringCafe listing URL does not match the source ID.")

            published = datetime.fromisoformat(row["datePosted"])
            workplace = WORKPLACES.get(row["workplaceType"])
            if not workplace or not now - FRESHNESS < published <= now:
                continue
            location = _location(row["location"], workplace)
            if not location:
                continue

            listing_url = urlunsplit((url.scheme, url.netloc, url.path, "", ""))
            jobs.append(
                RawJob(
                    source_id=SOURCE_ID,
                    external_id=job_id,
                    title=row["title"].strip(),
                    company=row["company"].strip(),
                    location=location,
                    workplace_type=workplace,
                    published_at=published,
                    source_url=listing_url,
                    apply_url=listing_url,
                )
            )
        self.crawl_complete = True
        return jobs
