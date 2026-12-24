from uuid import UUID

import httpx

from ingest.adapters.remotejobs_org import (
    API,
    ASHBY,
    ELEVENLABS_JOB,
    ELEVENLABS_LOCATION,
    ELEVENLABS_SOURCE_ID,
    RemoteJobsOrgAdapter,
)


def test_remotejobs_compares_feed_claims_with_listed_originals(monkeypatch):
    monkeypatch.setattr("ingest.adapters.remotejobs_org.COUNTRIES", ("KE", "ZA"))
    link = "https://remotejobs.org/remote-jobs/software-engineer"

    def candidate(n, title):
        return {
            "id": str(UUID(int=n + 10)),
            "employer_job_id": str(UUID(int=n)),
            "company": {"name": "Supabase"},
            "title": title,
            "employment_types": ["FULL_TIME"],
            "location": "Remote, Global",
            "posted_at": "2026-12-20T00:00:00Z",
            "apply_url": f"{link}-{n}",
        }

    originals = {
        1: ("Software Engineer", "Remote, Global", "FullTime", "Remote"),
        2: ("Software Engineer (limited)", "Remote, US", "FullTime", "Remote"),
        3: ("Software Engineer (contract)", "Remote, Global", "Contract", "Remote"),
        4: ("Software Engineer (hybrid)", "Remote, Global", "FullTime", "Hybrid"),
        5: ("Software Engineer (Kenya)", "Kenya", "FullTime", "Remote"),
    }

    def respond(request):
        if str(request.url).startswith(API):
            assert request.url.params["eligibility"] == "known"
            assert request.url.params["type"] == "full-time"
            return httpx.Response(
                200,
                json={
                    "data": [candidate(n, fields[0]) for n, fields in originals.items()]
                    + [candidate(6, "Software Engineer (missing)")],
                    "pagination": {},
                },
            )
        assert str(request.url) == f"{ASHBY}/supabase"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "jobUrl": f"https://jobs.ashbyhq.com/supabase/{UUID(int=n)}",
                        "title": title,
                        "location": location,
                        "employmentType": employment,
                        "workplaceType": workplace,
                        "isListed": True,
                    }
                    for n, (title, location, employment, workplace) in originals.items()
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = RemoteJobsOrgAdapter(client)
        jobs = adapter.fetch()
        assert adapter.crawl_complete

    assert [(job.location, str(job.apply_url)) for job in jobs] == [
        ("Remote · Worldwide", f"{link}-1"),
        ("Remote · Kenya", f"{link}-5"),
    ]


def test_elevenlabs_office_locations_need_explicit_global_posting_evidence(monkeypatch):
    monkeypatch.setattr("ingest.adapters.remotejobs_org.COUNTRIES", ("KE",))
    title = "Application Security Engineer - Agents platform"
    original = {
        "title": title,
        "location": "United Kingdom",
        "employmentType": "FullTime",
        "workplaceType": "Remote",
        "isListed": True,
        "jobUrl": f"https://jobs.ashbyhq.com/ElevenLabs/{ELEVENLABS_JOB}",
    }

    def respond(request):
        if str(request.url) == f"{ASHBY}/ElevenLabs":
            return httpx.Response(200, json={"jobs": [original]})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": ELEVENLABS_SOURCE_ID,
                        "company": {"name": "ElevenLabs"},
                        "title": title,
                        "employment_types": ["FULL_TIME"],
                        "posted_at": "2026-12-20T00:00:00Z",
                        "apply_url": "https://remotejobs.org/remote-jobs/security-engineer",
                    }
                ],
                "pagination": {},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = RemoteJobsOrgAdapter(client)
        assert adapter.fetch() == []
        original["descriptionPlain"] = " ".join(ELEVENLABS_LOCATION)
        assert [job.location for job in adapter.fetch()] == ["Remote · Worldwide"]
