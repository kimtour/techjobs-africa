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
from pilot.public_feeds import (
    EXTRA_FEEDS,
    RobotsDenied,
    job_schema,
    public_board,
    structured_candidate,
    workable_board,
)
from pilot.schema import timestamp
from pilot.search_hosts import PROVIDERS, SEARCH_SITES, build_queries

QUERIES = tuple(build_queries())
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
    if parsed.scheme != "https" or parsed.username or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if parsed.netloc.lower() != host:
        return None
    ats = next(
        (
            provider
            for provider, domains in SEARCH_SITES.items()
            if any(host == d or host.endswith("." + d) for d in domains)
        ),
        None,
    )
    path = unquote(parsed.path).strip("/")
    if ats == "Ashby":
        match = re.fullmatch(r"([\w .-]+)/([a-f0-9-]{36})(?:/application)?", path, re.I)
    elif ats in {"Greenhouse", "Lever"}:
        if ats == "Greenhouse":
            match = re.fullmatch(r"([\w.-]+)/jobs/(\d+)", path, re.I)
        else:
            match = re.fullmatch(r"([\w.-]+)/([a-f0-9-]{36})(?:/apply)?", path, re.I)
            if match:
                region = "api.eu.lever.co" if host == "jobs.eu.lever.co" else "api.lever.co"
                return ats, f"{region}/{match[1]}", match[2].lower()
    elif ats == "Workable":
        match = re.fullmatch(r"(?:([\w.-]+)/)?j/([a-f0-9]{10})(?:/apply)?", path, re.I)
        return (ats, "", match[2].upper()) if match else None
    elif ats == "JazzHR":
        match = re.fullmatch(
            r"(?:apply/jobs/details|app/share|apply)/([a-zA-Z0-9]{10})(?:/[^/]+)?", path
        )
        return (ats, host.split(".")[0], match[1]) if match else None
    elif ats == "Teamtailor":
        match = re.fullmatch(r"(?:[a-z-]+/)?jobs/(\d+)(?:-[^/]+)?", path)
        return (ats, host, match[1]) if match else None
    elif ats == "Breezy HR":
        match = re.fullmatch(r"p/([a-f0-9]{12,16})(?:-[^/]+)?", path)
        return (ats, host, match[1]) if match else None
    elif ats and path and not (ats == "BambooHR" and host == "www.bamboohr.com"):
        return ats, host, match_url(url)
    else:
        return None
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
        raise DiscoveryError("Too few free searches remain for this dry run.")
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


def verify(hits, baseline, client, workable_rows, now, seeds=None, *, accepted_rows=None):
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
    for url in sorted(
        hits,
        key=lambda u: (
            not (
                u.startswith("https://apply.workable.com/")
                and urlsplit(u).path.strip("/").split("/")[0] != "j"
            )
        ),
    ):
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
        if ats == "Workable":
            path = urlsplit(url).path.strip("/").split("/")
            if len(path) >= 3 and path[1] == "j":
                board = path[0].lower()
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", board):
                    board = ""
        groups[ats, board][key] = url

    for ats, boards in (seeds or {}).items():
        for board in boards:
            groups[ats, board]
    for (ats, board), keys in sorted(groups.items()):
        counts = tallies[ats]
        if ats == "Workable":
            rows = dict(workable_rows or {})
            if board and (any(key not in rows for key in keys) or not keys):
                try:
                    _, postings = workable_board(
                        client, board, shortcodes=None if not keys else {key[2] for key in keys}
                    )
                except (httpx.HTTPError, KeyError, ValueError, TypeError, SyntaxError):
                    counts["board_fetch_failed"] += len(keys)
                else:
                    for row in postings:
                        key = posting_key(row["url"])
                        if key:
                            rows.setdefault(key, row)
                            if seeds and board in seeds.get(ats, []) and key not in seen:
                                keys[key] = row["url"]
                                seen.add(key)
                                counts["direct_feed_candidates"] += 1
            if workable_rows is None:
                pending = [key for key in keys if key not in rows]
                counts["pending_workable_snapshot"] += len(pending)
                for key in pending:
                    keys.pop(key)
        elif ats in EXTRA_FEEDS or ats in {"Ashby", "Greenhouse"}:
            try:
                if ats in EXTRA_FEEDS:
                    _, postings = public_board(client, ats, board)
                    rows = {posting_key(row["url"]): row for row in postings}
                    rows.pop(None, None)
                else:
                    _, postings = board_jobs(client, ats, board)
                    rows = {
                        (ats, board, row["id"].rsplit(":", 1)[1].lower()): row for row in postings
                    }
            except (httpx.HTTPError, KeyError, ValueError, TypeError, SyntaxError):
                counts["board_fetch_failed"] += len(keys)
                continue
            if seeds and board in seeds.get(ats, []):
                for key, row in rows.items():
                    if key not in seen and key not in keys:
                        keys[key] = row["url"]
                        counts["direct_feed_candidates"] += 1
        else:
            rows = {}
            failed_keys = set()
            for key, url in keys.items():
                try:
                    row = structured_candidate(client, ats, key[2], url, now)
                except RobotsDenied:
                    counts["robots_or_policy_block"] += 1
                    failed_keys.add(key)
                    continue
                except (httpx.HTTPError, KeyError, ValueError, TypeError, SyntaxError):
                    counts["posting_fetch_failed"] += 1
                    failed_keys.add(key)
                    continue
                if row:
                    rows[key] = row
            keys = keys.keys() - failed_keys
        for key in sorted(keys):
            row = rows.get(key)
            if ats == "JazzHR" and row and not row["review"]:
                try:
                    payload = job_schema(client, row["url"])
                except (httpx.HTTPError, KeyError, ValueError, TypeError, SyntaxError):
                    payload = None
                if payload and payload.get("datePosted"):
                    row = {**row, "published": payload["datePosted"]}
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
                if accepted_rows is not None:
                    accepted_rows.append({**row, "published": published.isoformat()})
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
    parser.add_argument("--include-direct-boards", action="store_true")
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
            seeds = None
            if args.include_direct_boards:
                seeds = json.loads(Path("pilot/boards.json").read_text())
                seeds["Lever"] = [
                    board if "/" in board else f"api.lever.co/{board}"
                    for board in seeds.get("Lever", [])
                ]
            result = verify(hits, baseline, client, workable_rows, now, seeds)
        result["serpapi"] = usage
    except DiscoveryError as exc:
        parser.exit(2, f"{exc}\n")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in result.items() if key != "jobs"}, indent=2))


if __name__ == "__main__":
    main()
