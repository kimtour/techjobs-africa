from datetime import UTC, datetime

import httpx
import pytest

from pilot.public_feeds import RobotsDenied, public_board, structured_candidate
from pilot.search_discovery import posting_key


@pytest.mark.parametrize(
    "url,key",
    [
        (
            "https://watu.applytojob.com/apply/jobs/details/VQp9Dx8elD",
            ("JazzHR", "watu", "VQp9Dx8elD"),
        ),
        (
            "https://jobs.eu.lever.co/Yassir/0b1fc63b-c626-4ef0-8ff7-e464e9574b7a/apply",
            ("Lever", "api.eu.lever.co/Yassir", "0b1fc63b-c626-4ef0-8ff7-e464e9574b7a"),
        ),
        (
            "https://chapter2.teamtailor.com/jobs/42-data-engineer",
            ("Teamtailor", "chapter2.teamtailor.com", "42"),
        ),
        (
            "https://team4tech.breezy.hr/p/b5f01dea124b-ai-project-manager",
            ("Breezy HR", "team4tech.breezy.hr", "b5f01dea124b"),
        ),
    ],
)
def test_posting_links_route_to_exact_boards(url, key):
    assert posting_key(url) == key


def test_breezy_feed_uses_work_location_and_real_publication_date():
    def response(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(
            200,
            json=[
                {
                    "name": "Software Engineer",
                    "id": "b5f01dea124b",
                    "company": {"name": "Employer"},
                    "locations": [
                        {"city": "Nairobi", "country": {"name": "Kenya"}, "is_remote": True}
                    ],
                    "published_date": "2026-12-08T08:00:00Z",
                    "url": "https://example.breezy.hr/p/b5f01dea124b-software-engineer",
                }
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        count, rows = public_board(client, "Breezy HR", "example.breezy.hr")
    assert count == len(rows) == 1
    assert rows[0]["kenya"] and rows[0]["africa_remote"]
    assert rows[0]["published"] == "2026-12-08T08:00:00Z"


def test_structured_verification_respects_robots():
    def response(req):
        assert req.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /")

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        with pytest.raises(RobotsDenied):
            structured_candidate(
                client,
                "Workday",
                "id",
                "https://example.myworkdayjobs.com/job/123",
                datetime(2026, 12, 8, tzinfo=UTC),
            )


@pytest.mark.parametrize(
    "location,description",
    [
        ("Kenya", "This position is listed on behalf of a partner company."),
        ("Remote (Worldwide APAC)", "Location: India (remote)"),
        ("Worldwide", "Location: India (remote)"),
    ],
)
def test_discovery_holds_intermediaries_and_conflicting_remote_labels(location, description):
    from pilot.ats_direct import candidate

    row = candidate(
        "Lever",
        "test",
        "123",
        "Data Engineer",
        "Example",
        location,
        "remote",
        description,
        "https://jobs.lever.co/test/123",
    )
    assert row is None or row["review"]


def test_workable_verifies_employer_feed_without_daily_xml():
    now = datetime(2026, 12, 8, 16, tzinfo=UTC)
    shortcode = "62C90E09DE"
    origin = "https://apply.workable.com"
    original = f"{origin}/j/{shortcode}"
    from pilot.search_discovery import verify

    def respond(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow:")
        if request.url.path == "/api/v1/widget/accounts/genesis-analytics":
            return httpx.Response(
                200,
                json={
                    "name": "Genesis Analytics",
                    "jobs": [
                        {
                            "shortcode": shortcode,
                            "title": "Lead Engineer, AI Capability Hub",
                            "state": "Gauteng",
                            "country": "South Africa",
                            "url": original,
                            "application_url": original + "/apply?source=feed",
                            "published_on": "2026-12-02",
                        },
                        {
                            "shortcode": shortcode,
                            "title": "Lead Engineer, AI Capability Hub",
                            "state": "Nairobi",
                            "country": "Kenya",
                        },
                    ],
                },
            )
        assert request.url.path == f"/api/v2/accounts/genesis-analytics/jobs/{shortcode}"
        return httpx.Response(
            200,
            json={
                "shortcode": shortcode,
                "state": "published",
                "isInternal": False,
                "title": "Lead Engineer, AI Capability Hub",
                "workplace": "hybrid",
                "locations": [
                    {"city": "Johannesburg", "country": "South Africa"},
                    {"city": "Nairobi", "country": "Kenya"},
                ],
            },
        )

    leads = [original, f"{origin}/genesis-analytics/j/{shortcode}/"]
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        report = verify(leads, [], client, None, now)
    assert report["unique_verified"] == report["kenya"] == 1
    assert report["africa_remote"] == 0
    assert report["jobs"][0]["apply_url"] == original + "/apply?source=feed"
    assert report["by_provider"]["Workable"]["repeat_hits"] == 1
