from datetime import UTC, datetime

import httpx
import pytest

from ingest.ats_apify import (
    DATASCRAPERES,
    LOFOMACHINES,
    actor_input,
    free_allowance,
    queries_for,
    unpack,
)
from pilot.search_discovery import DiscoveryError


def test_kenya_queries_and_result_ceiling():
    queries = list(queries_for(datetime(2026, 12, 9, tzinfo=UTC)))
    assert len(queries) == len(set(queries)) == 12
    assert all(len(query) <= 500 for query in queries)
    assert sum("remote (" in query for query in queries) == 4
    assert all(query.endswith("after:2026-12-02") for query in queries)
    assert actor_input(LOFOMACHINES, queries)["maxItems"] == 50
    assert actor_input(DATASCRAPERES, queries)["endPage"] == 2
    results = [
        {"query": queries[0], "page": 1, "position": rank, "url": f"https://example.com/{rank}"}
        for rank in range(60, 0, -1)
    ]
    assert unpack(results, queries)[queries[0]] == [
        f"https://example.com/{rank}" for rank in range(1, 51)
    ]


def test_apify_requires_the_free_plan_and_a_hard_limit():
    plan = {"tier": "FREE", "monthlyBasePriceUsd": 0, "monthlyUsageCreditsUsd": 5}
    limits = {"limits": {"maxMonthlyUsageUsd": 5}, "current": {"monthlyUsageUsd": 1}}

    def respond(request):
        data = {"plan": plan} if request.url.path == "/users/me" else limits
        return httpx.Response(200, json={"data": data})

    with httpx.Client(
        base_url="https://apify.com", transport=httpx.MockTransport(respond)
    ) as client:
        assert free_allowance(client) == (5, 1)
        limits["limits"]["maxMonthlyUsageUsd"] = 10
        with pytest.raises(DiscoveryError):
            free_allowance(client)
        limits["limits"]["maxMonthlyUsageUsd"] = 5
        plan["tier"] = "BRONZE"
        with pytest.raises(DiscoveryError):
            free_allowance(client)


def test_query_revision_retries_only_supplemental_search(tmp_path, monkeypatch):
    from datetime import timedelta

    from ingest import ats_search
    from pilot.ats_direct import save

    now = datetime(2026, 12, 9, tzinfo=UTC)
    next_attempt = (now + timedelta(days=6)).timestamp()
    path = tmp_path / "ats-direct-search.json"
    save(
        path,
        {
            "discovery": "apify",
            "next_attempt": next_attempt,
            "usage": {
                "actors": [
                    {"actor": LOFOMACHINES, "status": "SUCCEEDED", "run_id": "first"},
                    {"actor": DATASCRAPERES, "status": "api_error", "http_status": 400},
                ]
            },
        },
    )
    monkeypatch.setenv("APIFY_TOKEN", "test")
    attempts = []

    def discover(token, now, actors):
        attempts.append(actors)
        return {DATASCRAPERES: set()}, {"actors": []}

    monkeypatch.setattr(ats_search, "discover", discover)
    with httpx.Client() as client:
        ats_search.collect_search(tmp_path, [], client, now)
        ats_search.collect_search(tmp_path, [], client, now + timedelta(hours=1))
    assert attempts == [(DATASCRAPERES,)]
    import json

    assert json.loads(path.read_text())["next_attempt"] == next_attempt
