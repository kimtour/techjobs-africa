import json
from datetime import date, datetime

import httpx
import pytest

from ingest.adapters.kenya_moja import (
    LISTING_URL,
    NAIROBI,
    KenyaMojaAdapter,
    _parse_job,
    _parse_listing,
)
from ingest.main import build_jobs

VACANCY = f"{LISTING_URL}/role-101"
NOW = datetime(2026, 12, 10, tzinfo=NAIROBI)


def listing(title, slug, next_page=""):
    return (
        f'<li data-testid="job-row"><div><h3><a href="/jobs/{slug}">{title}</a></h3>'
        '<a href="/companies/example">Example</a></div></li>'
        f'<a rel="next" href="{next_page}">Next</a>'
    )


def detail(
    title="Software Engineer",
    *,
    deadline="2026-12-10",
    apply="https://employer.test/1",
    description="Production line and food sanitation inspections.",
    **structured_fields,
):
    posting = {
        "@type": "JobPosting",
        "url": VACANCY,
        "title": title,
        "description": description,
        "datePosted": "2026-12-09T12:45:00+03:00",
        "validThrough": deadline,
        "jobLocation": {"address": {"addressLocality": "Meru", "addressCountry": "KE"}},
        **structured_fields,
    }
    return (
        f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        f'<a href="{apply}" data-testid="apply-end">Apply</a>'
    )


def test_bounded_fetch_follows_pagination_checks_titles_and_de_duplicates_links():
    responses = {
        "/jobs": listing("Software Engineer", "role-101", "/jobs?page=2"),
        "/jobs?page=2": listing("Marketing Assistant", "role-102", "/jobs?page=3"),
        "/jobs?industry=ict": listing("Sales Assistant", "role-103", "/jobs?industry=ict&page=2"),
        "/jobs?industry=ict&page=2": listing(
            "Software Engineer", "role-101", "/jobs?industry=ict&page=3"
        ),
        "/jobs?industry=ict&page=3": listing("Software Engineer", "role-101"),
        "/jobs/role-101": detail(deadline=None),
    }
    calls = []

    def respond(request):
        calls.append(request.url.raw_path.decode())
        return httpx.Response(200, text=responses[calls[-1]])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = KenyaMojaAdapter(client)
        jobs = build_jobs(adapter.fetch())

    assert adapter.crawl_complete
    assert calls == list(responses)
    assert len(jobs) == 1
    job = jobs[0]
    assert job.job_id == "kenya_moja:role-101"
    assert job.country == "Kenya"
    assert job.published_at.date() == date(2026, 12, 9)
    assert str(job.preferred_apply_url) == "https://employer.test/1"


def test_detail_rejects_nonsoftware_qa_and_expired_jobs_and_falls_back_for_homepage():
    assert _parse_job(detail("Quality Assurance Apprentice"), VACANCY, now=NOW) is None
    assert _parse_job(detail(deadline="2026-12-09"), VACANCY, now=NOW) is None
    job = _parse_job(detail(apply="https://employer.test/"), VACANCY, now=NOW)
    assert str(job.apply_url) == VACANCY


def test_denied_details_cannot_claim_a_complete_crawl():
    def respond(request):
        if str(request.url) == VACANCY:
            return httpx.Response(403)
        return httpx.Response(200, text=listing("Software Engineer", "role-101"))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = KenyaMojaAdapter(client)
        with pytest.raises(httpx.HTTPStatusError, match="403"):
            adapter.fetch()
    assert not adapter.crawl_complete


def test_streamed_card_fragments_are_parsed_without_running_the_page_script():
    markup = """
      <li data-testid="job-row"><div><h3><template id="P:4"></template></h3></div></li>
      <div hidden id="S:4"><a href="/jobs/role-101">Software Engineer</a></div>
      <script>$RS("S:4","P:4")</script>
    """
    assert _parse_listing(markup, LISTING_URL) == ([VACANCY], None)

    incomplete = '<li data-testid="job-row"><h3><template id="P:1"></template></h3></li>'
    with pytest.raises(ValueError, match="did not render"):
        _parse_listing(incomplete, LISTING_URL)


@pytest.mark.parametrize(
    ("title", "description", "category"),
    [
        (
            "Solutions Design Analyst M/F",
            "Document functional specifications for WMS and test inventory integrations.",
            "ERP / Enterprise Systems",
        ),
        (
            "Data & Digitization Lead",
            "Build analytics dashboards and put digital solutions into production.",
            "Technology Leadership",
        ),
        (
            "Director, Projects & Programmes  - Technology & Innovation",
            "Write technical specifications for engineering and own release readiness.",
            "Technical Product",
        ),
        (
            "Technical Support Consultant, Networking",
            "Provide technical support for networking protocols and interpret system logs.",
            "Networking",
        ),
        (
            "Graduate Trainee Programme-Engineering",
            "Build and test SaaS platform features alongside application engineers.",
            "Software Engineering",
        ),
        (
            "Operations Superstar / ClickUp Automations Expert",
            "Build complex automations and webhooks. Connect systems using n8n.",
            "AI / Machine Learning",
        ),
        (
            "Tech Role For Persons with Disability",
            "Maintain existing software systems and improve IT infrastructure.",
            "Application Support",
        ),
        (
            "Business Solutions- Senior Associate",
            "Develop enterprise applications using .NET and Python.",
            "Software Engineering",
        ),
    ],
)
def test_ambiguous_roles_require_technical_duties(title, description, category):
    assert _parse_listing(listing(title, "role-101"), LISTING_URL) == ([VACANCY], None)
    assert _parse_job(detail(title), VACANCY, now=NOW) is None
    raw = _parse_job(detail(title, description=description), VACANCY, now=NOW)
    assert raw is not None
    [job] = build_jobs([raw])
    assert job.title == " ".join(title.split())
    assert job.category == category
    assert job.category_source == "description_rule"
    assert "description" not in raw.model_dump()


def test_remote_description_match_uses_structured_applicant_locations():
    kwargs = {
        "title": "Director, Projects & Programmes - Technology & Innovation",
        "description": "Write technical specifications and plan user acceptance testing.",
        "jobLocationType": "TELECOMMUTE",
        "jobLocation": {"address": {"addressLocality": "Lagos, Nigeria"}},
    }

    assert (
        _parse_job(
            detail(**kwargs, applicantLocationRequirements={"name": "United States"}),
            VACANCY,
            now=NOW,
        )
        is None
    )
    raw = _parse_job(
        detail(**kwargs, applicantLocationRequirements=[{"name": "Kenya"}]),
        VACANCY,
        now=NOW,
    )
    assert raw is not None
    [job] = build_jobs([raw])
    assert (job.country, job.workplace_type, job.eligibility_level) == (
        "Kenya",
        "Remote",
        "CONFIRMED",
    )
