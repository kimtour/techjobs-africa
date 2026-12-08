"""Validate pilot export against TechKazi's existing vacancy schema."""

from datetime import datetime
from email.utils import parsedate_to_datetime

from ingest.models import CanonicalJob
from pilot.ats_direct import norm


def timestamp(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return parsedate_to_datetime(value)


def canonical(row):
    return CanonicalJob(
        job_id=row["id"],
        title=row["title"],
        normalized_title=norm(row["title"]),
        hiring_company=row["company"],
        normalized_company=norm(row["company"]),
        region=row["geography"][:120],
        workplace_type=row["workplace"],
        category=row["category"],
        eligibility_level="CONFIRMED",
        eligibility_source=row["ats"],
        eligibility_evidence=row["evidence"],
        preferred_apply_url=row["apply"],
        sources=["ats-direct"],
        source_publisher=row["ats"],
        published_at=timestamp(row["published"]),
        source_updated_at=timestamp(row["updated"]),
        first_seen_at=timestamp(row["first_seen"]),
    )
