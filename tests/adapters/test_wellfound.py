import json

import httpx
import pytest

from ingest.adapters.wellfound import WellfoundAdapter
from ingest.main import build_jobs


def listings(page):
    company = "StartupResult:1"
    jobs = {
        str(ident): {
            "id": str(ident),
            "slug": f"job-{ident}",
            "title": title,
            "locationNames": ["Nairobi"],
            "acceptedRemoteLocationNames": places,
            "remote": True,
            "remoteConfig": {"kind": "REMOTE"},
            "liveStartAt": 1794771877,
        }
        for ident, title, places in [
            (1, "Software Engineer", ["South Africa"]),
            (2, "Software Engineer", ["EMEA"]),
            (3, "Human Resources Manager", ["Kenya"]),
        ]
    }
    graph = {
        "ROOT_QUERY": {
            "talent": {
                f'seoLandingPageJobSearchResults({{"location":"africa","page":{page}}})': {
                    "pageCount": 2,
                    "startups": [{"__ref": company}],
                },
            }
        },
        company: {
            "name": "Example",
            "highlightedJobListings": [
                {"__ref": f"JobListingSearchResult:{ident}"} for ident in jobs
            ],
        },
        **{f"JobListingSearchResult:{ident}": row for ident, row in jobs.items()},
    }
    data = {"props": {"pageProps": {"apolloState": {"data": graph}}}}
    return f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>'


def test_africa_pages_keep_categorized_jobs_with_explicit_remote_location():
    pages = []

    def fetch(request):
        page = int(request.url.params.get("page", 1))
        pages.append(page)
        return httpx.Response(200, text=listings(page))

    with httpx.Client(transport=httpx.MockTransport(fetch)) as client:
        adapter = WellfoundAdapter(client)
        jobs = build_jobs(adapter.fetch())

    assert adapter.crawl_complete
    assert pages == [1, 2]
    assert [job.job_id for job in jobs] == ["wellfound:1"]
    assert jobs[0].country == "South Africa"
    assert jobs[0].workplace_type == "Remote"
    assert str(jobs[0].preferred_apply_url) == "https://wellfound.com/jobs/1-job-1"


def test_security_challenge_does_not_complete_crawl():
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(403))) as client:
        adapter = WellfoundAdapter(client)
        with pytest.raises(httpx.HTTPStatusError):
            adapter.fetch()
    assert not adapter.crawl_complete
