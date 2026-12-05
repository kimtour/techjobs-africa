import json
from datetime import date

import httpx
import pytest

from ingest.adapters.hiringcafe import SEARCHES, HiringCafeAdapter
from ingest.main import build_jobs


def search_payload(rows):
    sections = []
    for job_id, title, location, workplace in rows:
        url = f"https://hiringcafe.com/job/listing-{job_id}?utm_source=claude"
        sections.append(
            f"### [{title}]({url})\n**Example**\n- **Location:** {location}\n"
            f"- **Workplace:** {workplace}\n- **Posted:** 2025-01-12\n- **Job ID:** {job_id}\n"
            "\nDescription is not stored."
        )
    text = "## HiringCafe job results\n\n" + "\n\n---\n\n".join(sections)
    return {
        "result": {
            "_meta": {"hiringcafe.com/job-cards": {"returned": len(rows), "jobs": []}},
            "content": [{"type": "text", "text": text}],
        }
    }


def test_hiringcafe_default_search_covers_requested_workplaces_without_age_or_role_filter():
    rows = [
        ("a1", "Maintenance Assistant", "Mombasa, Kenya", "Onsite"),
        ("b2", "Grant Manager", "Berlin or Nairobi", "Hybrid"),
        ("c3", "Planned Giving Manager", "Kenya or Ghana", "Remote"),
        ("d4", "Regional Head", "Europe or Africa", "Remote"),
        ("e5", "Designer", "Worldwide", "Remote"),
        ("f6", "Backend Engineer", "EMEA", "Remote"),
        ("g7", "Backend Engineer", "South Africa", "Remote"),
        ("h8", "Engineer", "Africa", "Onsite"),
        ("i9", "Counselor", "Nairobi", "Field"),
    ]
    requests = []

    def search(request):
        arguments = json.loads(request.content)["params"]["arguments"]
        requests.append(arguments)
        return httpx.Response(200, json=search_payload(rows))

    with httpx.Client(transport=httpx.MockTransport(search)) as client:
        adapter = HiringCafeAdapter(client)
        raw_jobs = adapter.fetch()
        jobs = build_jobs(raw_jobs)
    assert adapter.crawl_complete
    assert requests == [
        {"location": location, "workplace_types": [workplace], "limit": 25}
        for location, workplace in SEARCHES
    ]
    assert [job.job_id for job in jobs] == [f"hiringcafe:{row[0]}" for row in rows[:5]]
    assert jobs[0].city == "Mombasa"
    assert jobs[0].workplace_type == "Onsite"
    assert jobs[0].category is None
    assert jobs[0].published_date == date(2025, 1, 12)
    assert build_jobs([raw_jobs[0].model_copy(update={"source_id": "myjobmag"})]) == []
    assert jobs[1].city == "Nairobi"
    assert jobs[1].workplace_type == "Hybrid"
    assert jobs[2].country == "Kenya"
    assert jobs[3].region == "Africa"
    assert jobs[4].region == "Worldwide"
    assert str(jobs[0].preferred_apply_url) == "https://hiringcafe.com/job/listing-a1"


def test_hiringcafe_partial_request_failure_keeps_search_incomplete():
    def blocked(request):
        return httpx.Response(429)

    with httpx.Client(transport=httpx.MockTransport(blocked)) as client:
        adapter = HiringCafeAdapter(client)
        with pytest.raises(httpx.HTTPStatusError):
            adapter.fetch()
    assert not adapter.crawl_complete
