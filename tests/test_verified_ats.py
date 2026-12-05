from datetime import UTC, datetime, timedelta

import httpx
import pytest

from ingest.adapters.verified_ats import VerifiedATSAdapter


def test_verified_ats_filters_date_geography_and_unreviewed_postings():
    now = datetime.now(UTC)
    api_jobs = {
        8397050: ("Countries: Canada, Ghana, Kenya and the United Kingdom.", now),
        8405468: ("Our staff travel to Kenya. Countries: Canada.", now),
        8432041: ("Countries: Kenya.", now - timedelta(days=22)),
    }

    def ats(request):
        path = request.url.path
        if request.url.host == "api.ashbyhq.com":
            return httpx.Response(200, json={"jobs": [{"id": "unreviewed", "isListed": True}]})
        job_id = int(path.rsplit("/", 1)[1])
        if job_id not in api_jobs:
            return httpx.Response(404)
        description, published = api_jobs[job_id]
        return httpx.Response(
            200,
            json={
                "absolute_url": f"https://job-boards.greenhouse.io/wikimedia/jobs/{job_id}",
                "id": job_id,
                "location": {"name": "Remote"},
                "content": description,
                "first_published": (published - timedelta(minutes=1)).isoformat(),
                "title": "Site Reliability Engineer",
                "company_name": "Wikimedia Foundation",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(ats)) as client:
        adapter = VerifiedATSAdapter(client)
        jobs = adapter.fetch()
    assert adapter.crawl_complete
    assert [job.external_id for job in jobs] == ["greenhouse:8397050"]
    assert jobs[0].location == "Remote · Kenya"
    assert str(jobs[0].apply_url) == "https://job-boards.greenhouse.io/wikimedia/jobs/8397050"


@pytest.mark.parametrize("status", [403, 429, 503])
def test_verified_ats_outage_cannot_count_as_a_complete_check(status):
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status))
    ) as client:
        adapter = VerifiedATSAdapter(client)
        with pytest.raises(httpx.HTTPStatusError):
            adapter.fetch()
        assert not adapter.crawl_complete
