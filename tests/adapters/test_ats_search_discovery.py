from datetime import UTC, datetime

import httpx
import pytest

from pilot.search_discovery import QUERIES, DiscoveryError, free_account, search, verify

ACCOUNT = {
    "plan_id": "free",
    "plan_monthly_price": 0,
    "account_status": "Active",
    "plan_searches_left": 250,
    "this_month_usage": 0,
}
NOW = datetime(2026, 12, 8, 17, tzinfo=UTC)
ASHBY = "https://jobs.ashbyhq.com/example/0b1fc63b-c626-4ef0-8ff7-e464e9574b7a"
GH = "https://job-boards.greenhouse.io/employer/jobs/"
WORKABLE = "https://apply.workable.com/j/AB1234CD56"


@pytest.mark.parametrize(
    "changes",
    [
        {"plan_id": "starter", "plan_monthly_price": 25},
        {"plan_searches_left": 2},
        {"this_month_usage": 195},
    ],
)
def test_search_refuses_paid_or_insufficient_accounts(changes):
    def respond(request):
        assert request.url.path == "/account.json"
        return httpx.Response(200, json={**ACCOUNT, **changes})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(DiscoveryError):
            search(client, "test-key")


def test_free_plan_issues_six_week_filtered_queries():
    queries = []

    def respond(request):
        if request.url.path == "/account.json":
            used = len(queries)
            return httpx.Response(
                200, json={**ACCOUNT, "this_month_usage": used, "plan_searches_left": 250 - used}
            )
        assert request.url.path == "/search.json"
        assert request.url.params["engine"] == "google"
        assert request.url.params["tbs"] == "qdr:w"
        queries.append(request.url.params["q"])
        if len(queries) == 2:
            return httpx.Response(
                200,
                json={
                    "search_metadata": {"status": "Success"},
                    "search_information": {"organic_results_state": "Fully empty"},
                    "error": "Google hasn't returned any results for this query.",
                },
            )

        return httpx.Response(
            200,
            json={"search_metadata": {"status": "Success"}, "organic_results": [{"link": ASHBY}]},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        hits, usage = search(client, "test-key")
    assert len(queries) == len(set(queries)) == len(QUERIES)
    assert len(hits) == len(QUERIES) - 1
    assert usage["account_usage_delta"] == len(QUERIES)


def test_account_http_errors_do_not_expose_key():
    transport = httpx.MockTransport(lambda req: httpx.Response(403))
    with httpx.Client(transport=transport) as client, pytest.raises(DiscoveryError) as error:
        free_account(client, "private-test-key")
    assert "private-test-key" not in str(error.value)


def test_live_posting_identity_date_window_dedup_and_eligibility():
    def respond(request):
        if request.url.host == "api.ashbyhq.com":
            assert request.url.path.endswith("/example")
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "title": "Software Engineer",
                            "isListed": True,
                            "location": "Nairobi, Kenya",
                            "workplaceType": "Remote",
                            "jobUrl": ASHBY,
                            "applyUrl": ASHBY + "/application",
                            "publishedAt": "2026-12-04T10:00:00Z",
                        }
                    ]
                },
            )
        assert request.url.host == "boards-api.greenhouse.io"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": i,
                        "title": title,
                        "location": {"name": location},
                        "absolute_url": GH + str(i),
                        "company_name": "Employer",
                        "first_published": published,
                        "updated_at": "2026-12-08T06:00:00Z",
                    }
                    for i, title, location, published in [
                        (1, "Data Engineer", "Remote, Ghana and Nigeria", "2026-12-03T10:00:00Z"),
                        (2, "DevOps Engineer", "Remote, Africa", ""),
                        (3, "Cloud Engineer", "Remote, Africa", "2026-11-23T10:00:00Z"),
                        (4, "Security Engineer", "Remote, EMEA", "2026-12-05T10:00:00Z"),
                        (
                            5,
                            "Site Reliability Engineer",
                            "Home based - Worldwide",
                            "2026-12-05T10:00:00Z",
                        ),
                    ]
                ]
            },
        )

    work_row = {
        "id": "Workable:Test employer:AB1234CD56",
        "title": "IT Support Engineer",
        "company": "Test employer",
        "published": "Tue, 08 Dec 2026 09:00:00 UTC",
        "url": WORKABLE,
        "apply": WORKABLE + "?utm_source=xml",
        "kenya": True,
        "africa_remote": False,
        "review": False,
        "category": "Technical Support",
        "geography": "Kenya",
    }
    baseline = [
        {
            "title": "Existing",
            "hiring_company": "Employer",
            "preferred_apply_url": GH.replace("job-boards.", "boards.") + "5",
        }
    ]
    hits = [
        ASHBY,
        ASHBY + "/application",
        WORKABLE,
        WORKABLE + "?utm_source=google",
        "https://apply.workable.com/company",
        *[GH + str(i) for i in range(1, 6)],
    ]
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        report = verify(hits, baseline, client, {("Workable", "", "AB1234CD56"): work_row}, NOW)
    assert report["unique_verified"] == 3
    assert report["kenya"] == 2 and report["africa_remote"] == 2 and report["both"] == 1
    assert report["ignored_result_urls"] == 1
    assert report["by_provider"]["Greenhouse"]["existing_duplicates"] == 1
    assert report["by_provider"]["Greenhouse"]["missing_publication_date"] == 1
    assert report["by_provider"]["Greenhouse"]["outside_window_or_invalid_date"] == 1
    assert report["by_provider"]["Greenhouse"]["eligibility_review"] == 1
    assert report["by_provider"]["Ashby"]["repeat_hits"] == 1
    assert report["jobs"][-1]["apply_url"] == work_row["apply"]


def test_workable_hits_remain_pending_without_complete_daily_snapshot():
    with httpx.Client() as client:
        result = verify([WORKABLE], [], client, None, NOW)
    assert result["workable_snapshot_available"] is False
    assert result["by_provider"]["Workable"]["pending_workable_snapshot"] == 1
    assert result["unique_verified"] == 0


def test_production_discovery_reuses_verified_result_during_cooldown(tmp_path, monkeypatch):
    from datetime import timedelta

    from ingest import ats_search

    monkeypatch.setenv("APIFY_TOKEN", "test-key")
    monkeypatch.setattr(
        ats_search,
        "discover",
        lambda *_: (
            {"actor-a": {ASHBY}, "actor-b": {ASHBY}},
            {"queries": 12, "credit_delta_usd": 0.1, "remaining_usd": 4.8},
        ),
    )

    def fake_verify(hits, baseline, client, workable, now, *, accepted_rows):
        assert hits == [ASHBY]
        accepted_rows.append({"id": "Ashby:example:1", "published": NOW.isoformat()})
        return {
            "by_provider": {"Ashby": {"unique_verified": 1}},
            "window_start": (NOW - timedelta(days=7)).isoformat(),
            "window_end": NOW.isoformat(),
            "unique_verified": 1,
            "jobs": [{"id": "Ashby:example:1"}],
        }

    monkeypatch.setattr(ats_search, "verify", fake_verify)
    rows = ats_search.collect_search(tmp_path, [], None, NOW)
    assert rows[0]["first_seen"] == NOW.isoformat()

    def unexpected(*args, **kwargs):
        pytest.fail("Second refresh within the week should use cached search results")

    monkeypatch.setattr(ats_search, "discover", unexpected)
    monkeypatch.setattr(ats_search, "verify", unexpected)
    assert ats_search.collect_search(tmp_path, [], None, NOW + timedelta(hours=6)) == rows
