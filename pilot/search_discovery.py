"""Dry-run Google discovery through a verified SerpApi Free account."""

import argparse
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

import httpx

from pilot.ats_direct import board_jobs, match_url, norm
from pilot.schema import timestamp

PROVIDERS = ("Ashby", "Greenhouse", "Workable")
HOSTS = {
    "jobs.ashbyhq.com": "Ashby",
    "job-boards.greenhouse.io": "Greenhouse",
    "boards.greenhouse.io": "Greenhouse",
    "apply.workable.com": "Workable",
}
QUERIES = (
    "site:jobs.ashbyhq.com (Kenya OR Nairobi) (software OR data OR technology)",
    "site:jobs.ashbyhq.com remote (Africa OR worldwide) (engineer OR security OR cloud)",
    "(site:job-boards.greenhouse.io OR site:boards.greenhouse.io) (Kenya OR Nairobi) "
    "(software OR data OR ICT)",
    "(site:job-boards.greenhouse.io OR site:boards.greenhouse.io) remote "
    "(Africa OR worldwide) (software OR engineering OR DevOps)",
    "site:apply.workable.com (Kenya OR Nairobi) (developer OR software OR ICT OR data)",
    "site:apply.workable.com remote (Africa OR worldwide) (engineer OR security OR cloud)",
)
EAT = ZoneInfo("Africa/Nairobi")
MONTHLY_CAP = 200


class DiscoveryError(Exception):
    """A reportable error containing no credential or raw provider response."""


def posting_key(url):
    """Extract a native posting identity without requesting the search result URL."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    ats = HOSTS.get(parsed.netloc.lower())
    if parsed.scheme != "https" or not ats:
        return None
    path = unquote(parsed.path).strip("/")
    if ats == "Ashby":
        match = re.fullmatch(r"([\w .-]+)/([a-f0-9-]{36})(?:/application)?", path, re.I)
    elif ats == "Greenhouse":
        match = re.fullmatch(r"([\w.-]+)/jobs/(\d+)", path, re.I)
    else:
        match = re.fullmatch(r"(?:[\w.-]+/)?j/([a-z0-9]+)(?:/apply)?", path, re.I)
        return (ats, "", match[1].upper()) if match else None
    return (ats, match[1].casefold(), match[2].lower()) if match else None


def serp_get(client, endpoint, **parameters):
    try:
        response = client.get(f"https://serpapi.com/{endpoint}", params=parameters)
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPStatusError as exc:
        raise DiscoveryError(f"SerpApi returned HTTP {exc.response.status_code}.") from None
    except (httpx.RequestError, ValueError):
        raise DiscoveryError("SerpApi could not be reached or returned invalid JSON.") from None
    if not isinstance(data, dict):
        raise DiscoveryError(f"SerpApi {endpoint} returned an invalid response.")
    if data.get("error"):
        # SerpApi documents this sentinel on successful zero-result searches.
        empty_search = (
            endpoint == "search.json"
            and data.get("search_metadata", {}).get("status") == "Success"
            and data.get("search_information", {}).get("organic_results_state") == "Fully empty"
            and not data.get("organic_results")
            and data["error"] == "Google hasn't returned any results for this query."
        )
        if not empty_search:
            raise DiscoveryError(f"SerpApi {endpoint} returned an error response.")
    return data


def free_account(client, token):
    account = serp_get(client, "account.json", api_key=token)
    if (
        str(account.get("plan_id", "")).casefold() != "free"
        or account.get("plan_monthly_price") != 0
        or str(account.get("account_status", "")).casefold() != "active"
    ):
        raise DiscoveryError("The SerpApi account did not confirm an active $0 Free plan.")
    left = account.get("plan_searches_left")
    used = account.get("this_month_usage")
    if type(left) is not int or type(used) is not int or min(used, left) < 0:
        raise DiscoveryError("SerpApi did not confirm the remaining free-plan allowance.")
    return used, left


def search(client, token):
    used, left = free_account(client, token)
    if min(left, MONTHLY_CAP - used) < len(QUERIES):
        raise DiscoveryError("Too few free searches remain for this six-query dry run.")
    hits = []
    for query in QUERIES:
        data = serp_get(
            client,
            "search.json",
            api_key=token,
            engine="google",
            q=query,
            gl="ke",
            hl="en",
            tbs="qdr:w",
        )
        organic = data.get("organic_results", [])
        if (
            not isinstance(organic, list)
            or data.get("search_metadata", {}).get("status") != "Success"
        ):
            raise DiscoveryError("SerpApi did not confirm a completed Google search.")
        hits.extend(item["link"] for item in organic if isinstance(item.get("link"), str))
    end_used, end_left = free_account(client, token)
    return hits, {
        "queries": len(QUERIES),
        "account_usage_delta": end_used - used,
        "free_searches_remaining": end_left,
    }


def recent_timestamp(value, now):
    try:
        published = timestamp(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if published and published.tzinfo is None:
        published = published.replace(tzinfo=EAT)
    return published if published and now - timedelta(days=7) <= published <= now else None


def load_workable(data_dir, now):
    digest = hashlib.sha256(b"Workable:global").hexdigest()[:16]
    path = data_dir / "state/ats-direct" / f"{digest}.json"
    if not path.exists():
        return None
    state = json.loads(path.read_text())
    age = now.timestamp() - state.get("attempt_at", 0)
    if state.get("status") != "complete" or not 0 <= age <= 86400:
        return None
    rows = {}
    for row in state["rows"]:
        for url in (row["url"], row["apply"]):
            if key := posting_key(url):
                rows[key] = row
    return rows


def company_title(company, title):
    return norm(company or ""), norm(title or "")


def verify(hits, baseline, client, workable_rows, now):
    live_ids = set()
    live_links = set()
    live_titles = set()
    for job in baseline:
        live_titles.add(
            company_title(job.get("hiring_company") or job.get("posting_company"), job["title"])
        )
        posting = job.get("ats_posting") or {}
        for url in (
            job.get("preferred_apply_url"),
            posting.get("exact_apply_url"),
            posting.get("original_url"),
        ):
            if url:
                live_links.add(match_url(url))
                if key := posting_key(url):
                    live_ids.add(key)
    tallies = {ats: Counter() for ats in PROVIDERS}
    groups = defaultdict(dict)
    seen = set()
    verified = []
    ignored = 0
    for url in hits:
        key = posting_key(url)
        if not key:
            ignored += 1
            continue
        ats, board, _ = key
        tallies[ats]["search_hits"] += 1
        if key in seen:
            tallies[ats]["repeat_hits"] += 1
            continue
        seen.add(key)
        if key in live_ids or match_url(url) in live_links:
            tallies[ats]["existing_duplicates"] += 1
            continue
        groups[ats, board][key] = url

    for (ats, board), keys in sorted(groups.items()):
        counts = tallies[ats]
        if ats == "Workable":
            if workable_rows is None:
                counts["pending_workable_snapshot"] += len(keys)
                continue
            rows = workable_rows
        else:
            try:
                _, postings = board_jobs(client, ats, board)
            except (httpx.HTTPError, KeyError, ValueError, TypeError):
                counts["board_fetch_failed"] += len(keys)
                continue
            rows = {(ats, board, row["id"].rsplit(":", 1)[1].lower()): row for row in postings}
        for key in keys:
            row = rows.get(key)
            if not row:
                counts["not_verified_open_tech"] += 1
            elif row["review"] or not (row["kenya"] or row["africa_remote"]):
                counts["eligibility_review"] += 1
            elif not row["published"]:
                counts["missing_publication_date"] += 1
            elif not (published := recent_timestamp(row["published"], now)):
                counts["outside_window_or_invalid_date"] += 1
            else:
                identity = company_title(row["company"], row["title"])
                links = {match_url(row["url"]), match_url(row["apply"])}
                if links & live_links or identity in live_titles:
                    counts["duplicate_or_title_review"] += 1
                    continue
                live_links.update(links)
                live_titles.add(identity)
                verified.append(
                    {
                        "ats": ats,
                        "id": row["id"],
                        "company": row["company"],
                        "title": row["title"],
                        "category": row["category"],
                        "apply_url": row["apply"],
                        "published_at": published.isoformat(),
                        "geography": row["geography"],
                        "kenya": row["kenya"],
                        "africa_remote": row["africa_remote"],
                    }
                )
                counts["unique_verified"] += 1
                counts["kenya"] += row["kenya"]
                counts["africa_remote"] += row["africa_remote"]
                counts["both"] += row["kenya"] and row["africa_remote"]

    return {
        "window_start": (now - timedelta(days=7)).astimezone(EAT).isoformat(),
        "window_end": now.astimezone(EAT).isoformat(),
        "by_provider": tallies,
        "ignored_result_urls": ignored,
        "workable_snapshot_available": workable_rows is not None,
        "unique_verified": len(verified),
        "kenya": sum(row["kenya"] for row in verified),
        "africa_remote": sum(row["africa_remote"] for row in verified),
        "both": sum(row["kenya"] and row["africa_remote"] for row in verified),
        "jobs": verified,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    token = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not token:
        parser.exit(2, "SERPAPI_API_KEY is missing. No searches were sent.\n")
    try:
        now = datetime.now(UTC)
        baseline = json.loads((args.data_dir / "public/jobs.json").read_text())["jobs"]
        if not baseline:
            raise DiscoveryError("Supply a nonempty accepted TechKazi job snapshot.")
        workable_rows = load_workable(args.data_dir, now)
        with httpx.Client(timeout=25) as client:
            hits, usage = search(client, token)
            result = verify(hits, baseline, client, workable_rows, now)
        result["serpapi"] = usage
    except DiscoveryError as exc:
        parser.exit(2, f"{exc}\n")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in result.items() if key != "jobs"}, indent=2))


if __name__ == "__main__":
    main()
