import json
from datetime import UTC, datetime, timedelta

import pytest

from ingest.adapters.hiringcafe import HiringCafeAdapter
from ingest.main import build_jobs


def make_job(job_id, location, workplace, days=1):
    return {
        "id": job_id,
        "title": "Backend Engineer",
        "company": "Example",
        "location": location,
        "workplaceType": workplace,
        "datePosted": (datetime.now(UTC) - timedelta(days=days)).isoformat(),
        "applyUrl": f"https://hiringcafe.com/job/backend-engineer-{job_id}?utm_source=chatgpt",
    }


def test_hiringcafe_import_filters_age_geography_and_workplace(monkeypatch):
    rows = [
        make_job("a1", "Nairobi County, Kenya", "Hybrid"),
        make_job("b2", "Germany or Kenya or South Africa", "Remote"),
        make_job("c3", "Europe or Africa", "Remote"),
        make_job("d4", "EMEA", "Remote"),
        make_job("e5", "South Africa", "Remote"),
        make_job("f6", "Mombasa, Kenya", "Onsite"),
        make_job("g7", "Worldwide", "Remote", days=22),
    ]
    rows[0]["applyUrl"] = "https://hiringcafe.com/job/backend-engineer-cape-town-a1"
    monkeypatch.setenv("HIRINGCAFE_JOBS", json.dumps(rows))
    adapter = HiringCafeAdapter()
    jobs = build_jobs(adapter.fetch())
    assert adapter.crawl_complete
    assert [job.job_id for job in jobs] == ["hiringcafe:a1", "hiringcafe:b2", "hiringcafe:c3"]
    assert jobs[0].workplace_type == "Hybrid"
    assert jobs[0].city == "Nairobi"
    assert jobs[0].country == "Kenya"
    assert jobs[1].country == "Kenya"
    assert jobs[2].region == "Africa"
    assert (
        str(jobs[0].preferred_apply_url)
        == "https://hiringcafe.com/job/backend-engineer-cape-town-a1"
    )


def test_hiringcafe_import_requires_a_matching_provider_url(monkeypatch):
    row = make_job("a1", "Nairobi", "Onsite")
    row["applyUrl"] = "https://hiringcafe.com/job/backend-engineer-b2"
    monkeypatch.setenv("HIRINGCAFE_JOBS", json.dumps([row]))
    adapter = HiringCafeAdapter()
    with pytest.raises(ValueError, match="source ID"):
        adapter.fetch()
    assert not adapter.crawl_complete
