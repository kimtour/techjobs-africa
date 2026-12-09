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
    assert sum("remote (" in query for query in queries) == 4
    assert all(query.endswith("after:2026-12-02") for query in queries)
    assert actor_input(LOFOMACHINES, queries)["maxItems"] == 50
    assert actor_input(DATASCRAPERES, queries)["endPage"] == 5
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
