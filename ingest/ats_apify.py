"""Run the two ATS discovery Actors within an authenticated Apify Free allowance."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx

from pilot.search_discovery import EAT, DiscoveryError
from pilot.search_hosts import SEARCH_SITES

LOFOMACHINES = "lofomachines/google-serp-scraper"
DATASCRAPERES = "datascraperes/google-serp-scraper"
CAPS = {LOFOMACHINES: 0.35, DATASCRAPERES: 0.08}
RESULT_LIMIT = 50
QUERY_REVISION = 3
DATA_QUERY_INDEXES = (1, 2, 3, 6)  # Greenhouse, Ashby, enterprise, and ICT in Kenya
DATA_PAGE_LIMIT = 2
QUERY_MAX_CHARS = 500
PLATFORM_RESERVE = 0.15
TERMINAL = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}

# Eight Kenya searches with no remote requirement, and four remote searches.
# Group related ATS hosts so the weekly search fits five runs per billing month.
ASHBY = ("Ashby",)
GREENHOUSE = ("Greenhouse",)
WORKABLE = ("Workable",)
TECH_ATS = ("Lever", "JazzHR", "Teamtailor", "Breezy HR", "Recruitee")
ENTERPRISE = ("SmartRecruiters", "Workday", "Oracle Careers")
LONG_TAIL = (
    "Zoho Recruit",
    "BambooHR",
    "Taleo",
    "Oracle Recruiting Cloud",
    "SAP SuccessFactors",
    "Pinpoint",
    "Personio",
    "Homerun",
    "Rippling",
)
CORE_ROLES = (
    '("software engineer" OR developer OR "data engineer" OR "data scientist" '
    'OR DevOps OR cybersecurity OR "machine learning")'
)
KENYA_LOCAL = (
    '(Kenya OR Nairobi OR Mombasa OR Kisumu OR Nakuru OR Eldoret OR Kiambu OR "Nairobi County")'
)
KENYA_SUPPORT = (
    '("ICT officer" OR "IT officer" OR "IT support" OR "systems administrator" '
    'OR "network engineer" OR "ERP analyst" OR "technology intern")'
)
AFRICA_REMOTE = (
    'remote (Africa OR Kenya OR "East Africa" OR "South Africa" OR Nigeria OR Ghana '
    'OR "Sub-Saharan Africa" OR worldwide OR "anywhere in the world")'
)


def queries_for(now):
    after = (now.astimezone(EAT) - timedelta(days=7)).date().isoformat()
    searches = [
        (WORKABLE, KENYA_LOCAL, CORE_ROLES),
        (GREENHOUSE, KENYA_LOCAL, CORE_ROLES),
        (ASHBY, KENYA_LOCAL, CORE_ROLES),
        (ENTERPRISE, KENYA_LOCAL, CORE_ROLES),
        (TECH_ATS, KENYA_LOCAL, CORE_ROLES),
        (LONG_TAIL, "(Kenya OR Nairobi OR Mombasa)", "(developer OR data OR cybersecurity OR ICT)"),
        (WORKABLE + ENTERPRISE, KENYA_LOCAL, KENYA_SUPPORT),
        (ASHBY + GREENHOUSE + TECH_ATS, KENYA_LOCAL, KENYA_SUPPORT),
        (WORKABLE + ENTERPRISE, AFRICA_REMOTE, CORE_ROLES),
        (ASHBY + GREENHOUSE + LONG_TAIL[2:5], AFRICA_REMOTE, CORE_ROLES),
        (TECH_ATS + LONG_TAIL[5:7], AFRICA_REMOTE, CORE_ROLES),
        (LONG_TAIL[:2] + LONG_TAIL[7:], AFRICA_REMOTE, CORE_ROLES),
    ]
    for providers, scope, roles in searches:
        domains = [d for provider in providers for d in SEARCH_SITES[provider]]
        selector = " OR ".join(f"site:{domain}" for domain in domains)
        if len(domains) > 1:
            selector = f"({selector})"
        yield f"{selector} {scope} {roles} after:{after}"


def free_allowance(client):
    account = client.get("users/me").raise_for_status().json()["data"]
    limits = client.get("users/me/limits").raise_for_status().json()["data"]
    plan = account["plan"]
    ceiling = limits["limits"]["maxMonthlyUsageUsd"]
    included = plan["monthlyUsageCreditsUsd"]
    used = limits["current"]["monthlyUsageUsd"]
    if (
        plan["tier"] != "FREE"
        or plan["monthlyBasePriceUsd"] != 0
        or not 0 < ceiling <= included <= 5
        or not 0 <= used <= ceiling
    ):
        raise DiscoveryError("Apify Free credit limit could not be confirmed")
    return ceiling, used


def actor_input(actor, queries):
    if actor == LOFOMACHINES:
        return {
            "query": queries,
            "maxItems": RESULT_LIMIT,
            "country": "ke",
            "language": "en",
            "timeRange": "week",
        }
    return {
        "queries": queries,
        "startPage": 1,
        "endPage": DATA_PAGE_LIMIT,
        "country": "ke",
        "language": "en",
    }


def unpack(dataset, queries):
    matches = defaultdict(list)
    for item in dataset:
        term = item.get("query") or item.get("keyword")
        url = item.get("url")
        if term in queries and isinstance(url, str):
            try:
                order = int(item.get("page", 1)), int(item["position"])
            except (ValueError, KeyError, TypeError):
                continue
            if order[0] >= 1 and order[1] >= 1:
                matches[term].append((order, url))
    return {
        term: [url for _, url in sorted(results)[:RESULT_LIMIT]]
        for term, results in matches.items()
    }


def run_actor(client, actor, queries, cap):
    summary = {"actor": actor}
    try:
        slug = actor.replace("/", "~")
        run = (
            client.post(
                f"acts/{slug}/runs",
                params={"maxTotalChargeUsd": cap, "timeout": 270, "memory": 256},
                json=actor_input(actor, queries),
            )
            .raise_for_status()
            .json()["data"]
        )
        summary["run_id"] = run["id"]
        print(f"ATS Direct Apify: started {actor} ({run['id']})", flush=True)
        for _ in range(7):
            if run["status"] in TERMINAL:
                break
            run = (
                client.get(f"actor-runs/{run['id']}", params={"waitForFinish": 45})
                .raise_for_status()
                .json()["data"]
            )
        status = run["status"]
        if status == "SUCCEEDED" and "time budget reached" in (run.get("statusMessage") or ""):
            status = "partial_time_limit"
        summary.update(status=status, usage_usd=run.get("usageTotalUsd"))
        dataset = (
            client.get(
                f"datasets/{run['defaultDatasetId']}/items",
                params={"clean": "true", "limit": len(queries) * RESULT_LIMIT},
            )
            .raise_for_status()
            .json()
        )
        results = unpack(dataset, queries)
        summary.update(
            queries_with_results=len(results),
            results=sum(map(len, results.values())),
        )
        return summary, {url for urls in results.values() for url in urls}
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        summary.update(status="api_error", error_type=type(exc).__name__)
        if isinstance(exc, httpx.HTTPStatusError):
            summary["http_status"] = exc.response.status_code
        return summary, set()


def discover(token, now, actors):
    queries = list(queries_for(now))
    if any(len(query) > QUERY_MAX_CHARS for query in queries):
        raise DiscoveryError("An ATS search query exceeds the provider input limit")
    with httpx.Client(
        base_url="https://api.apify.com/v2/",
        timeout=60,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        ceiling, before = free_allowance(client)
        if ceiling - before < sum(CAPS[actor] for actor in actors) + PLATFORM_RESERVE:
            raise DiscoveryError(
                f"Apify free credits too low for a full refresh (${ceiling - before:.3f})"
            )
        tasks = []
        if LOFOMACHINES in actors:
            tasks.append((LOFOMACHINES, queries, CAPS[LOFOMACHINES]))
        if DATASCRAPERES in actors:
            cap = CAPS[DATASCRAPERES] / len(DATA_QUERY_INDEXES)
            tasks.extend((DATASCRAPERES, [queries[index]], cap) for index in DATA_QUERY_INDEXES)
        with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            pending = [pool.submit(run_actor, client, *task) for task in tasks]
            outcomes = [task.result() for task in pending]
        usage = {"queries": len(queries), "limit_per_query": RESULT_LIMIT}
        try:
            _, after = free_allowance(client)
        except (DiscoveryError, httpx.HTTPError, KeyError, TypeError, ValueError):
            pass
        else:
            usage.update(
                credit_delta_usd=round(after - before, 6), remaining_usd=round(ceiling - after, 6)
            )
    usage["actors"] = [summary for summary, _ in outcomes]
    actor_hits = defaultdict(set)
    for summary, hits in outcomes:
        actor_hits[summary["actor"]].update(hits)
    return actor_hits, usage
