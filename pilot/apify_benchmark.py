"""Compare capped Apify searches using the existing ATS verification pipeline."""

import argparse
import json
import os
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from pilot.apify_preflight import preflight
from pilot.search_discovery import EAT, load_workable, posting_key, verify

CAPS = {
    "apify/google-search-scraper": 0.50,
    "datascraperes/google-serp-scraper": 0.50,
    "scrape.badger/google-search-scraper": 0.015,
    "eiv/google-search-scraper": 0.25,
    "lofomachines/google-serp-scraper": 0.55,
    "santamaria-automations/google-search-scraper": 0.55,
    "hyperbach/google-search-scraper": 0.60,
}
BADGER = "scrape.badger/google-search-scraper"
TERMINAL = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
RESULT_LIMIT = 20


def actor_input(actor, queries):
    user = actor.split("/")[0]
    if actor == BADGER:
        return {
            "q": queries[0],
            "gl": "ke",
            "hl": "en",
            "max_pages": 2,
            "num": 10,
            "tbs": "qdr:w",
            "mode": "fast",
        }
    if user == "lofomachines":
        return {
            "query": queries,
            "maxItems": RESULT_LIMIT,
            "country": "ke",
            "language": "en",
            "timeRange": "week",
        }
    if user == "datascraperes":
        return {"queries": queries, "startPage": 1, "endPage": 2, "country": "ke", "language": "en"}
    if user == "santamaria-automations":
        return {
            "queries": queries,
            "countryCode": "ke",
            "languageCode": "en",
            "maxPagesPerQuery": 2,
            "resultsPerPage": 10,
            "serpLayout": "basic",
        }
    return {
        "queries": "\n".join(queries),
        "countryCode": "ke",
        "languageCode": "en",
        "maxPagesPerQuery": 2,
        "quickDateRange": "w1",
    }


def free_usage(token):
    state = preflight(token)
    plan = state["plan"]
    included = plan["monthlyUsageCreditsUsd"]
    ceiling = state["monthly_max"]
    if (
        plan["tier"] != "FREE"
        or plan["monthlyBasePriceUsd"] != 0
        or not 0 < ceiling <= included <= 5
    ):
        raise RuntimeError("Apify does not have a verified Free plan with a hard credit limit")
    return ceiling, state["monthly_used"]


def run_actor(client, actor, queries):
    actor_slug = actor.replace("/", "~")
    settings = {"maxTotalChargeUsd": CAPS[actor], "timeout": 240}
    if actor.startswith("santamaria-automations/"):
        settings["memory"] = 512
    run_info = {"actor": actor, "queries": len(queries)}
    try:
        response = client.post(
            f"acts/{actor_slug}/runs", params=settings, json=actor_input(actor, queries)
        )
        if response.is_error:
            error = response.json().get("error", {})
            run_info.update(status=f"HTTP {response.status_code}", error_type=error.get("type"))
            return run_info, []
        run = response.json()["data"]
        print(f"Started {actor} {run['id']}", flush=True)
        path = f"actor-runs/{run['id']}"
        if actor == BADGER:
            run_info["query"] = queries[0]
        run_info["id"] = run["id"]
        for _ in range(8):
            if run["status"] in TERMINAL:
                break
            time.sleep(1)
            run = client.get(path, params={"waitForFinish": 45}).raise_for_status().json()["data"]
        run_info.update(
            status=run["status"],
            usage_usd=run.get("usageTotalUsd"),
            charged_events=run.get("chargedEventCounts"),
        )
        rows = (
            client.get(
                f"datasets/{run['defaultDatasetId']}/items", params={"clean": "true", "limit": 3000}
            )
            .raise_for_status()
            .json()
        )
        if rows:
            run_info["dataset_fields"] = sorted(rows[0].keys())
        print(f"Finished {actor} {run['id']} {run['status']} {len(rows)} rows", flush=True)
        return run_info, rows
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        run_info.update(status="API error", error_type=type(exc).__name__)
        return run_info, []


def unpack(dataset, queries):
    results = defaultdict(list)
    covered = set()
    for item in dataset:
        term = next(
            (
                item[k]
                for k in (
                    "searchQuery",
                    "query",
                    "keyword",
                    "q",
                    "searchTerm",
                    "search_query",
                    "inputQuery",
                )
                if item.get(k)
            ),
            None,
        )
        page = item.get("page", item.get("pageNumber", 1))
        if isinstance(term, dict):
            page = term.get("page", page)
            term = next((term[k] for k in ("term", "q", "query", "keyword") if term.get(k)), None)
        if not isinstance(term, str):
            term = queries[0] if len(queries) == 1 else ""
        if term.startswith("https://"):
            term = parse_qs(urlsplit(term).query).get("q", [""])[0]
        term = term.strip()
        if term not in queries:
            continue
        covered.add(term)
        organic = next(
            (
                item[key]
                for key in ("organicResults", "organic_results", "organic", "results")
                if isinstance(item.get(key), list)
            ),
            None,
        )
        if organic is None:
            kind = str(item.get("type") or item.get("resultType") or "organic").lower()
            organic = (
                [item] if kind in {"organic", "organic_result", "organicresult", "natural"} else []
            )
        for index, entry in enumerate(organic, 1):
            if not isinstance(entry, dict):
                continue
            url = entry.get("url") or entry.get("link") or entry.get("href")
            if isinstance(url, str):
                position = entry.get("position") or entry.get("rank") or index
                try:
                    order = (int(page), int(position))
                except (ValueError, TypeError):
                    order = (1, index)
                results[term].append((order, url))
    return {
        query: [url for _, url in sorted(entries)[:RESULT_LIMIT]]
        for query, entries in results.items()
    }, covered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    token = os.environ["APIFY_TOKEN"].strip()
    now = datetime.now(UTC)
    baseline = json.loads((args.data_dir / "public/jobs.json").read_text())["jobs"]
    if not baseline:
        raise RuntimeError("The accepted TechKazi job snapshot is empty")
    after = (now.astimezone(EAT) - timedelta(days=7)).date().isoformat()
    query_file = Path(__file__).with_name("apify_queries.txt")
    queries = list(
        dict.fromkeys(
            f"{line} after:{after}" for line in query_file.read_text().splitlines() if line.strip()
        )
    )
    ceiling, before = free_usage(token)
    budget = sum(cap * (len(queries) if actor == BADGER else 1) for actor, cap in CAPS.items())
    if before + budget + 0.30 > ceiling:
        raise RuntimeError("The benchmark caps plus platform reserve exceed remaining free credits")
    print(
        f"{len(queries)} queries on each actor; event caps ${budget:.2f}; "
        f"free credits available ${ceiling - before:.4f}",
        flush=True,
    )
    runs = defaultdict(list)
    results = defaultdict(lambda: defaultdict(list))
    coverage = defaultdict(set)
    tasks = [(actor, queries) for actor in CAPS if actor != BADGER]
    tasks += [(BADGER, [q]) for q in queries]
    with httpx.Client(
        base_url="https://api.apify.com/v2/",
        timeout=65,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = {
                pool.submit(run_actor, client, actor, batch): (actor, batch)
                for actor, batch in tasks
            }
            for future in as_completed(pending):
                actor, batch = pending[future]
                run, dataset = future.result()
                runs[actor].append(run)
                unpacked, covered = unpack(dataset, batch)
                coverage[actor].update(covered)
                for query, urls in unpacked.items():
                    results[actor][query].extend(urls)
    _, after_usage = free_usage(token)
    report = {
        "queries": queries,
        "result_limit": RESULT_LIMIT,
        "runs": dict(runs),
        "credit_used_before_usd": before,
        "credit_used_after_usd": after_usage,
        "credit_delta_usd": after_usage - before,
        "search_results": {actor: dict(by_query) for actor, by_query in results.items()},
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    actor_urls = {
        actor: {url for urls in results[actor].values() for url in urls} for actor in CAPS
    }
    union = set().union(*actor_urls.values())
    accepted = []
    with httpx.Client(timeout=12) as client:
        verified = verify(
            sorted(union),
            baseline,
            client,
            load_workable(args.data_dir, now),
            now,
            accepted_rows=accepted,
        )
    actor_keys = {
        actor: {posting_key(url) for url in urls} - {None} for actor, urls in actor_urls.items()
    }
    scores = {}
    for actor in CAPS:
        jobs = [
            job
            for job, row in zip(verified["jobs"], accepted, strict=True)
            if ({posting_key(row["url"]), posting_key(row["apply"])} - {None}) & actor_keys[actor]
        ]
        scores[actor] = {
            "query_rows_returned": len(coverage[actor]),
            "queries_with_organic_results": len(results[actor]),
            "organic_results": sum(map(len, results[actor].values())),
            "unique_ats_postings": len(actor_keys[actor]),
            "run_statuses": dict(Counter(run["status"] for run in runs[actor])),
            "credits_usd": sum(run.get("usage_usd") or 0 for run in runs[actor]),
            "verified": len(jobs),
            "kenya": sum(job["kenya"] for job in jobs),
            "africa_remote": sum(job["africa_remote"] for job in jobs),
            "verified_by_ats": dict(Counter(job["ats"] for job in jobs)),
            "verified_job_ids": [job["id"] for job in jobs],
        }
    report.update(verification=verified, actors=scores)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(scores, indent=2), flush=True)


if __name__ == "__main__":
    main()
