import json

import httpx
import pytest

from ingest.adapters.wellfound import WellfoundAdapter, _job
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


def test_africa_pages_keep_technical_jobs_and_flag_emea_for_verification():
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
    assert [job.job_id for job in jobs] == ["wellfound:1", "wellfound:2"]
    assert jobs[1].region == "EMEA"
    assert jobs[1].eligibility_level == "VERIFY"
    assert jobs[0].country == "South Africa"
    assert jobs[0].workplace_type == "Remote"
    assert str(jobs[0].preferred_apply_url) == "https://wellfound.com/jobs/1-job-1"


def test_security_challenge_does_not_complete_crawl():
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(403))) as client:
        adapter = WellfoundAdapter(client)
        with pytest.raises(httpx.HTTPStatusError):
            adapter.fetch()
    assert not adapter.crawl_complete


@pytest.mark.parametrize(
    ("title", "offices", "accepted", "kind", "category", "region"),
    [
        (
            "Senior ML Scientist Edge/Multilingual",
            ["Lagos"],
            [],
            "ONSITE_OR_REMOTE",
            "AI / Machine Learning",
            "Worldwide",
        ),
        (
            "Senior Back-End Software Engineer",
            ["Cairo"],
            [],
            "REMOTE",
            "Software Engineering",
            "Worldwide",
        ),
        (
            "Research Staff, LLMs [EMEA - Remote]",
            ["Emeabiam"],
            [],
            "REMOTE",
            "AI / Machine Learning",
            "EMEA",
        ),
        ("Incident Operations Commander - EMEA", ["Emeabiam"], [], None, "DevOps / SRE", "EMEA"),
        (
            "Principal Implementation Engineer, Customer Support",
            ["Emeabiam"],
            [],
            None,
            "Application Support",
            "EMEA",
        ),
        ("Software Engineer", [], ["Everywhere"], None, "Software Engineering", "Worldwide"),
        ("Engineering Manager", ["Laramie", "Emeabiam"], ["North America"], None, None, None),
        ("Mobile Software Engineer", ["Apac"], [], "REMOTE", None, None),
        ("Software Engineer (APAC)", ["Bangkok"], [], "REMOTE", None, None),
        ("Software Engineer", ["Emeabiam"], ["Ireland"], None, None, None),
        ("Software Engineer", [], None, "REMOTE", None, None),
    ],
)
def test_reported_job_remote_scope_and_technical_titles(
    title, offices, accepted, kind, category, region
):
    job = _job(
        {
            "id": "123",
            "slug": "example-role",
            "title": title,
            "remote": True,
            "locationNames": offices,
            "acceptedRemoteLocationNames": accepted,
            "remoteConfig": {"kind": kind} if kind else None,
        },
        "Example",
    )
    if category is None:
        assert job is None
        return
    (canonical,) = build_jobs([job])
    assert (canonical.category, canonical.region) == (category, region)
    assert canonical.eligibility_level == ("VERIFY" if region == "EMEA" else "CONFIRMED")


def test_cofounder_requires_explicit_technical_leadership_role():
    record = {
        "id": "123",
        "slug": "co-founder",
        "title": "Co-Founder",
        "remote": True,
        "locationNames": ["Lagos"],
        "acceptedRemoteLocationNames": [],
        "remoteConfig": {"kind": "REMOTE"},
    }
    generic = _job(record, "Example")
    technical = _job({**record, "primaryRoleTitle": "CTO"}, "Example")
    assert generic is not None and technical is not None
    assert build_jobs([generic]) == []
    assert build_jobs([technical])[0].category == "Technology Leadership"


def test_reviewed_uk_only_listing_is_excluded_despite_emea_label():
    assert (
        _job(
            {
                "id": "4630064",
                "slug": "principal-implementation-engineer-customer-support",
                "title": "Principal Implementation Engineer, Customer Support",
                "remote": True,
                "locationNames": ["Emeabiam"],
                "acceptedRemoteLocationNames": [],
            },
            "Example",
        )
        is None
    )
